"""Workspace file operations that behave identically on Windows, macOS, Linux and WSL."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import time
from uuid import uuid4

# Windows refuses to rename a folder while an antivirus or the search indexer is
# reading a file just written in it. Elsewhere a PermissionError is final.
RENAME_DELAYS = (.05, .1, .2, .4, .8) if os.name == 'nt' else ()


def read_json(path):
    """
    Read a UTF-8 JSON file, whatever the locale encoding.

    Parameters
    ----------
    path : path-like
        File to read. A byte order mark (added by some Windows editors) is accepted.

    Returns
    -------
    data : object
        Decoded JSON content.

    Raises
    ------
    OSError
        When the file cannot be read.
    ValueError
        When the content is not valid UTF-8 JSON.
    """
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write_json(path, data, *, indent=None):
    """
    Write a UTF-8 JSON file atomically, with the same bytes on every platform.

    Parameters
    ----------
    path : path-like
        File to create or replace.
    data : object
        JSON-serializable content.
    indent : int, optional
        Indentation passed to ``json.dumps``.

    Returns
    -------
    None

    Raises
    ------
    OSError
        When the file cannot be written or replaced; no temporary file is left.
    """
    path = Path(path)
    payload = json.dumps(data, indent=indent).encode('utf-8')
    tmp = path.with_name(f'.{path.name}.{uuid4().hex[:8]}')
    try:
        tmp.write_bytes(payload)
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


@contextmanager
def staging(root, prefix):
    """
    Provide a temporary folder in ``root``, removed on exit.

    Unlike ``tempfile``, the folder gets the ordinary permissions of ``root``:
    a private temporary folder would pass its access list on to the workspace
    moved out of it on Windows, hiding it from the other users of the library.

    Parameters
    ----------
    root : path-like
        Existing parent folder, on the same volume as the final destination.
    prefix : str
        Start of the folder name.

    Yields
    ------
    folder : pathlib.Path
        Empty folder.

    Raises
    ------
    OSError
        When the folder cannot be created.
    """
    folder = Path(root) / (prefix + uuid4().hex[:8])
    folder.mkdir()
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def move_folder(source, target):
    """
    Rename a folder on one volume, waiting out transient Windows locks.

    Parameters
    ----------
    source, target : path-like
        Existing folder and its new path, which must not exist.

    Returns
    -------
    None

    Raises
    ------
    OSError
        When the folder still cannot be renamed, or the target exists.
    """
    for delay in (*RENAME_DELAYS, None):
        try:
            os.rename(source, target)
            return
        except PermissionError:
            if delay is None or os.path.exists(target):
                raise
            time.sleep(delay)
