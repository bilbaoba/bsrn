"""Behaviour that differs between Windows, macOS, Linux and WSL, reproduced on any of them."""
import _thread
import json
import mimetypes
import os
import socket
import sqlite3
import stat
import types
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip('fastapi')
pytest.importorskip('plotly')
pytest.importorskip('uvicorn')
from fastapi.testclient import TestClient

from bsrn.review import ReviewSession
from bsrn.studio import app, cli, files, server
from bsrn.studio.demo import demo
from bsrn.studio.library import Library
from test_studio_library import archive_bytes, fake_import


@pytest.fixture
def connections(monkeypatch):
    """Every SQLite connection opened during the test."""
    opened = []
    connect = sqlite3.connect

    def tracked(*args, **kwargs):
        opened.append(connect(*args, **kwargs))
        return opened[-1]
    monkeypatch.setattr(sqlite3, 'connect', tracked)
    return opened


def is_closed(db):
    try:
        db.execute('SELECT 1')
    except sqlite3.ProgrammingError:
        return True
    return False


def test_no_connection_is_open_when_a_workspace_moves(tmp_path, monkeypatch, connections):
    """Windows cannot rename or delete a folder containing an open journal."""
    fake_import(monkeypatch)
    moves = []
    rename = os.rename

    def checked(source, target):
        assert connections and all(is_closed(db) for db in connections)
        moves.append(Path(target).parent.name)
        rename(source, target)
    monkeypatch.setattr(files.os, 'rename', checked)

    lib = Library(tmp_path / 'lib')
    key = lib.import_archive('run0226.dat', archive_bytes())['id']
    lib.adopt(demo(tmp_path / 'demo').root)
    lib.catalogue()
    lib.delete(key, expected_revision=0, dataset_id=lib.get(key).manifest['dataset_id'])
    assert moves == ['lib', 'lib', '.trash']
    assert all(is_closed(db) for db in connections)


def test_unicode_and_spaces_in_paths(tmp_path, monkeypatch):
    fake_import(monkeypatch)
    raw = archive_bytes().replace(b'\n', b'\r\n')
    lib = Library(tmp_path / 'Données été 站 (RUN)' / 'ma bibliothèque')
    key = lib.import_archive('run0226.dat', raw)['id']
    lib.get(key).append('ANNOTATE', operator='Zoé', expected_revision=0, comment='vérifié ☀',
                        selection={'start': '2026-02-01T00:00:00Z', 'end': '2026-02-01T00:01:00Z',
                                   'variables': ['ghi']})
    assert lib.source(key)[1] == raw  # archive bytes, line endings included
    result = lib.delete(key, expected_revision=1, dataset_id=lib.get(key).manifest['dataset_id'])
    recovered = ReviewSession.open(lib.root / '.trash' / result['recovery'])
    assert recovered.history()[0]['comment'] == 'vérifié ☀'


def test_adopted_files_are_not_read_only(tmp_path):
    source = demo(tmp_path / 'demo').root
    (source / 'manifest.json').chmod(stat.S_IREAD)
    lib = Library(tmp_path / 'lib')
    copy = lib.root / lib.adopt(source)
    (source / 'manifest.json').chmod(stat.S_IREAD | stat.S_IWRITE)
    assert (copy / 'manifest.json').stat().st_mode & stat.S_IWRITE


def test_failed_import_leaves_no_staging_folder(tmp_path, monkeypatch):
    fake_import(monkeypatch)
    lib = Library(tmp_path / 'lib')

    def refuse(source, target):
        raise OSError('disk error')
    monkeypatch.setattr(files.os, 'rename', refuse)
    with pytest.raises(OSError, match='disk error'):
        lib.import_archive('run0226.dat', archive_bytes())
    assert list(lib.root.iterdir()) == []


def test_move_folder_waits_for_transient_locks(tmp_path, monkeypatch):
    rename = os.rename
    attempts = []

    def locked(source, target):
        attempts.append(source)
        if len(attempts) < 3:
            raise PermissionError('in use')
        rename(source, target)
    monkeypatch.setattr(files.os, 'rename', locked)
    (tmp_path / 'a').mkdir()
    monkeypatch.setattr(files, 'RENAME_DELAYS', ())
    with pytest.raises(PermissionError):
        files.move_folder(tmp_path / 'a', tmp_path / 'b')
    monkeypatch.setattr(files, 'RENAME_DELAYS', (0, 0))
    files.move_folder(tmp_path / 'a', tmp_path / 'b')
    assert (tmp_path / 'b').is_dir() and len(attempts) == 3


def test_json_files_are_utf8_and_atomic(tmp_path, monkeypatch):
    path = tmp_path / 'x.json'
    files.write_json(path, {'name': 'Réunion'}, indent=2)
    before = path.read_bytes()
    assert b'\r' not in before and files.read_json(path) == {'name': 'Réunion'}

    def busy(source, target):
        raise PermissionError('in use')
    monkeypatch.setattr(files.os, 'replace', busy)
    with pytest.raises(PermissionError):
        files.write_json(path, {})
    assert path.read_bytes() == before and list(tmp_path.iterdir()) == [path]


def test_profiles_saved_by_a_windows_editor(tmp_path):
    from bsrn.studio.auth import Profiles, password_hash
    config = tmp_path / 'users.json'
    entry = {'role': 'operator', 'station': 'RUN', 'password_hash': password_hash('a-long-test-password')}
    config.write_bytes(b'\xef\xbb\xbf' + json.dumps({'zoé': entry}, ensure_ascii=False).encode('utf-8'))
    assert list(Profiles(Library(tmp_path / 'lib'), config).entries) == ['zoé']


def test_media_types_ignore_the_system_tables(tmp_path, monkeypatch):
    wrong = types.SimpleNamespace(guess_type=lambda *args, **kwargs: ('text/plain', None))
    monkeypatch.setattr(mimetypes, '_db', wrong)
    client = TestClient(app.create_app(demo(tmp_path / 'demo')))
    assets = Path(app.__file__).parent / 'assets'
    names = [p.relative_to(assets) for p in assets.rglob('*') if p.is_file()]
    assert names
    for name in names:
        response = client.get('/assets/' + name.as_posix())
        assert response.status_code == 200
        assert response.headers['content-type'] == app.MEDIA_TYPES[name.suffix]
    assert client.get('/').headers['content-type'] == 'text/html; charset=utf-8'
    assert client.get('/plotly.js').headers['content-type'].startswith('text/javascript')
    etag = client.get('/assets/js/main.js').headers['etag']
    assert client.get('/assets/js/main.js', headers={'if-none-match': etag}).status_code == 304


def test_csv_line_endings_do_not_depend_on_the_platform(tmp_path, monkeypatch):
    client = TestClient(app.create_app(demo(tmp_path / 'demo')))
    monkeypatch.setattr(os, 'linesep', '\r\n')
    assert b'\r' not in client.get('/api/export.csv?revision=0&draft=true').content


def test_port_conflict_is_reported(tmp_path, capsys):
    with server.bind(0) as busy:
        port = busy.getsockname()[1]
        with pytest.raises(server.PortUnavailable):
            server.bind(port)
        with pytest.raises(SystemExit) as stop:
            cli.main(['--demo', '--workspace', str(tmp_path / 'demo'), '--port', str(port), '--no-browser'])
    assert stop.value.code == 1
    assert f'Port {port} is not available' in capsys.readouterr().err
    with pytest.raises(server.PortUnavailable):
        server.bind(70000)


def test_browser_opens_once_ready_and_interrupt_stops_cleanly(tmp_path, monkeypatch):
    seen = []

    def browser(url):
        try:
            with urllib.request.urlopen(url, timeout=10) as response:
                seen.append((url, response.status))
        finally:
            _thread.interrupt_main()  # Ctrl+C
        return True
    monkeypatch.setattr(server, 'open_url', browser)
    server.serve(demo(tmp_path / 'demo'), port=0)
    (url, status), = seen
    assert status == 200
    port = int(url.rsplit(':', 1)[1])
    with socket.socket() as s:
        assert s.connect_ex((server.HOST, port)) != 0


def test_wsl_uses_the_windows_browser(monkeypatch):
    calls = []
    monkeypatch.delenv('BROWSER', raising=False)
    monkeypatch.setattr(server.platform, 'release', lambda: '6.6.87.2-microsoft-standard-WSL2')
    monkeypatch.setattr(server.shutil, 'which', lambda name: '/win/' + name if name == 'explorer.exe' else None)
    monkeypatch.setattr(server.subprocess, 'run', lambda command, **kwargs: calls.append(command))
    monkeypatch.setattr(server.webbrowser, 'open', lambda url: calls.append(url) or True)
    assert server.open_url('http://x') and calls == [['/win/explorer.exe', 'http://x']]
    monkeypatch.setenv('BROWSER', 'firefox')
    assert server.open_url('http://x') and calls[1:] == ['http://x']
