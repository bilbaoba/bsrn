"""Studio metadata editing and creation of data versions, from the API to the new file."""
import gzip

import pytest
from fastapi.testclient import TestClient

from bsrn.archive import header
from bsrn.review.session import Conflict
from bsrn.studio.app import create_app
from bsrn.studio.library import Library
from test_studio_header import metadata_text
from test_studio_library import archive_bytes

pytest.importorskip('bsrn.dataset')


def raw_archive(version=0):
    """Synthetic February 2026 with a complete header."""
    data = archive_bytes()
    return metadata_text(version).encode('ascii') + data[data.index(b'*C0100'):]


class Api:
    def __init__(self, lib, key):
        self.client, self.key = TestClient(create_app(library=lib)), key
        self.headers = {'x-studio-token': self.client.get('/api/library').json()['token']}

    def get(self, path, **params):
        return self.client.get(path, params=dict(workspace=self.key, **params))

    def post(self, path, **body):
        return self.client.post(path, params=dict(workspace=self.key), headers=self.headers, json=body)

    def record(self, code, revision=0):
        rows = self.get('/api/metadata', revision=revision).json()['records']
        return next(r for r in rows if r['code'] == code)

    def save(self, code, fields, revision, comment='', operator='tester'):
        return self.post('/api/metadata', record=code, fields=fields, comment=comment, operator=operator, expected_revision=revision)


@pytest.fixture
def api(tmp_path):
    lib = Library(tmp_path / 'lib')
    return Api(lib, lib.import_archive('run0226.dat', raw_archive())['id'])


def test_edit_undo_and_export(api):
    state = api.get('/api/metadata', revision=0).json()
    assert [r['code'] for r in state['records']] == list(header.TITLES) and state['checks'] == []
    assert [r['code'] for r in state['records'] if not r['present']] == ['0005', '0006']
    fields = dict(api.record('0002')['fields'], deputyName='C. Deputy')
    proposed = api.post('/api/metadata/preview', record='0002', fields=fields).json()
    assert 'C. Deputy' in proposed['text'] and not proposed['errors']
    assert api.get('/api/history.json').json()['events'] == []
    assert api.save('0002', fields, 0, 'New deputy').json()['action'] == 'METADATA'
    edited = api.record('0002', 1)
    assert edited['edited'] and edited['last_edit']['comment'] == 'New deputy' and edited['text'] == proposed['text']
    assert not api.record('0002', 0)['edited']
    # Only the edited record differs in the export; the source stays as imported.
    raw = raw_archive()
    out = api.get('/api/archive', revision=1, format='dat', draft=True).content
    changed = {a[0] for a, b in zip(header.blocks(raw), header.blocks(out)) if raw[a[1]:a[3]] != out[b[1]:b[3]]}
    assert changed - {'0100'} == {'0002'}
    assert api.get('/api/archive', revision=1, format='original').content == raw
    undo = api.post('/api/action', action='UNDO', target=1, operator='tester', expected_revision=1)
    assert undo.status_code == 200 and not api.record('0002', 2)['edited']


def test_refused_changes(api):
    fields = api.record('0008')['fields']
    assert api.save('0008', fields, 0).status_code == 422  # nothing changed
    wrong = dict(instruments=[dict(fields['instruments'][0], model='X' * 16)] + fields['instruments'][1:])
    preview = api.post('/api/metadata/preview', record='0008', fields=wrong).json()
    assert preview['text'] is None and preview['errors'][0]['path'] == 'instruments.0.model'
    assert api.save('0008', wrong, 0).status_code == 400
    assert api.save('0004', None, 0).status_code == 400  # compulsory record
    assert api.save('0100', {}, 0).status_code == 400
    good = dict(instruments=[dict(fields['instruments'][0], model='CMP 21')] + fields['instruments'][1:])
    assert api.save('0008', good, 5).status_code == 409  # stale revision
    assert api.save('0008', good, 0, operator='').status_code == 400
    assert api.post('/api/metadata', record='0008', fields=good).status_code == 400
    assert api.post('/api/action', action='METADATA', record='0008', fields=good, operator='x', expected_revision=0).status_code == 400
    assert api.get('/api/history.json').json()['events'] == []
    # The identity of the file is fixed: only the quantities of LR0001 can change.
    identity = dict(api.record('0001')['fields'], stationNumber=1, version=7, quantities=[2, 3])
    assert api.save('0001', identity, 0).json()['fields'] == dict(api.record('0001')['fields'], quantities=[2, 3])


def test_copy_from_another_month_and_access(api, tmp_path):
    lib = Library(tmp_path / 'lib')
    other = lib.import_archive('run0226.dat', raw_archive(3).replace(b'A. Scientist', b'Z. Scientist'))['id']
    cab = lib.import_archive('cab0226.dat', raw_archive().replace(b' 82  2 2026', b' 53  2 2026'))['id']
    copied = api.get('/api/metadata/from', source=other, record='0002').json()
    assert copied['fields']['scientistName'] == 'Z. Scientist'
    assert api.get('/api/metadata/from', source=cab, record='0002').status_code == 400
    assert api.get('/api/metadata/from', source=other, record='0005').status_code == 400
    reader = Api(Library(lib.root, role='executive'), api.key)
    assert reader.get('/api/metadata', revision=0).status_code == 200
    assert reader.save('0002', copied['fields'], 0).status_code == 403
    assert reader.post('/api/versions/create', version=1, operator='x', expected_revision=0).status_code == 403
    stranger = Api(Library(lib.root, station='CAB', role='operator', operator='cab'), api.key)
    assert stranger.get('/api/metadata', revision=0).status_code == 403
    mine = Api(Library(lib.root, station='CAB', role='operator', operator='cab'), cab)
    assert mine.get('/api/metadata/from', source=other, record='0002').status_code == 403


def review(session):
    """Override one anomaly, reject and flag some minutes, then validate the month."""
    def append(action, **values):
        session.append(action, operator='tester', expected_revision=len(session.history()), **values)

    def minutes(start, end):
        return dict(start=f'2026-02-03T{start}:00Z', end=f'2026-02-03T{end}:00Z', variables=['lwd'])

    queue = [e for e in session.queue() if e['priority'] != 'missing']
    if queue:
        append('ACCEPT', reason='OTHER', selection={k: queue[0][k] for k in ('start', 'end', 'variables')})
    append('REJECT', reason='OTHER', selection=minutes('08:00', '08:10'))
    append('SUSPECT', reason='OTHER', selection=minutes('09:00', '09:05'))
    waiting = [e['id'] for e in session.queue() if e['priority'] != 'missing' and e.get('status') != 'reviewed']
    for i in range(0, len(waiting), 500):
        append('REVIEW_EVENTS', event_ids=waiting[i:i+500], comment='Checked')
    for day in session.summary():
        append('VALIDATE_DAY', day=day['day'])


def test_raw_version_becomes_version_one(tmp_path):
    """Complete path with the real import, QC and writer."""
    lib = Library(tmp_path / 'lib')
    raw = raw_archive()
    key = lib.import_archive('run0226.dat', raw)['id']
    api, session = Api(lib, key), lib.get(key)
    fields = api.record('0008')['fields']
    fields['instruments'][0]['model'] = 'CMP 21'
    assert api.save('0008', fields, 0).status_code == 200

    def create(version):
        return api.post('/api/versions/create', version=version, operator='tester', expected_revision=len(session.history()))

    assert 'Final check' in create(1).json()['error']
    review(session)
    revision = len(session.history())
    check = api.get('/api/final-check', revision=revision).json()
    assert not check['blocked'] and check['source_version'] == 0
    if check['warnings']:
        assert api.post('/api/final-ack', expected_revision=revision, comment='ok', operator='tester',
                        check_digest=check['check_digest']).status_code == 200
    revision = len(session.history())
    refused = api.get('/api/archive', revision=revision, format='dat')
    assert refused.status_code == 400 and 'v0' in refused.json()['error']
    assert create(0).status_code == create(100).status_code == create('1').status_code == 400
    with pytest.raises(Conflict):
        lib.create_version(key, 1, expected_revision=revision - 1, operator='tester')
    assert len(lib.catalogue()) == 1

    made = create(1)
    assert made.status_code == 200, made.text
    child_key = made.json()['id']
    assert create(1).status_code == 400  # already in the library
    assert len(session.history()) == revision  # the parent review is untouched
    row = next(w for w in lib.catalogue() if w['id'] == child_key)
    assert (row['source_version'], row['parent']['version'], row['parent']['revision']) == (1, 0, revision)
    assert row['validated'] == row['days'] - len(made.json()['carried']['to_review'])

    child = lib.get(child_key)
    out = gzip.decompress(lib.source(child_key)[1])
    before, after = ({b[0]: text[b[1]:b[3]] for b in header.blocks(text)} for text in (raw, out))
    assert {c for c in before if before[c] != after[c]} == {'0001', '0008', '0100'}
    assert header.read_header(out)['0001']['fields']['version'] == 1
    assert header.read_header(out)['0008']['fields'] == fields
    # Rejected minutes are missing in the new file; the suspect flag is carried over.
    data = child.effective_data()['lwd']
    assert data.loc['2026-02-03 08:00':'2026-02-03 08:09'].isna().all()
    assert data.loc['2026-02-03 08:10':'2026-02-03 08:59'].notna().all()
    manual = child._projection(child.history())[1]['lwd']
    assert manual.eq('SUSPECT').sum() == 5
    assert all(e['operator'] == 'tester' for e in child.history())
