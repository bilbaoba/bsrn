"""Metadata editing: archive header records as journaled, reversible decisions.

The source file is never modified. The current header is the one of the source with
the active ``METADATA`` journal entries on top; it is written at export time only.
"""
from bsrn.archive import header
from bsrn.review.session import NoChange
from . import archives


def _load(session, source, events):
    """Records of the source file, current fields of every record, LR4000 presence."""
    meta, payload = source()
    raw = archives.unpack(meta['filename'], payload)
    records = header.read_header(raw)
    edits = session.header_edits(events)
    current = {code: edits[code] if code in edits else records[code]['fields']
               for code in header.TITLES if edits.get(code, code in records)}
    has_lr4000 = any(code == '4000' for code, *_ in header.blocks(raw))
    return records, edits, current, has_lr4000


def _problems(code, fields, original):
    if fields is None:
        return [], []
    return header.validate_record(code, fields, original)[1:]


def describe(session, source, events):
    """
    Current metadata records of a workspace, for display and editing.

    Parameters
    ----------
    session : bsrn.review.ReviewSession
        Workspace.
    source : callable
        Returns the verified ``(metadata, bytes)`` of the original archive.
    events : list of dict
        Journal up to the revision to describe.

    Returns
    -------
    result : dict
        ``records`` (one per LR0001–LR0009: fields, text, state and problems) and
        ``checks`` (inconsistencies between records).

    Raises
    ------
    ValueError
        When the original archive cannot be verified.
    """
    records, edits, current, has_lr4000 = _load(session, source, events)
    active = session._active(events)
    last = {e['record']: e for e in events if e['action'] == 'METADATA' and active.get(e['revision'])}
    out = []
    for code, title in header.TITLES.items():
        original = records.get(code)
        original_fields = original['fields'] if original else None
        fields = current.get(code)
        edited = code in edits and fields != original_fields
        text = original['text'] if original else None
        if edited:
            text = header.format_record(code, fields, original['marker'] if original else None) if fields else None
        errors, notices = _problems(code, fields, original_fields)
        entry = last.get(code)
        out.append(dict(
            code=code, title=title, present=code in current, edited=edited,
            optional=code in header.OPTIONAL, fields=fields, blank=header.blank(code),
            text=text, source_fields=original_fields, source_text=original['text'] if original else None,
            error=original['error'] if original and not edited else None, notices=errors + notices,
            last_edit={k: entry[k] for k in ('revision', 'operator', 'created_at', 'comment')} if entry else None))
    return dict(revision=len(events), records=out,
                checks=header.cross_checks(current, session.manifest['station'], has_lr4000))


def _validated(records, code, fields):
    """Normalized fields, blocking errors and notices of a proposed record."""
    if code not in header.TITLES:
        raise ValueError('Unknown metadata record')
    original = records.get(code)
    if fields is None:
        if original and code not in header.OPTIONAL:
            raise ValueError(f'LR{code} is compulsory and cannot be removed')
        return None, [], []
    if not isinstance(fields, dict):
        raise ValueError('Invalid metadata fields')
    if code == '0001':
        # The file identity is fixed; the version is chosen when a version is created.
        if not original or not original['fields']:
            raise ValueError('LR0001 cannot be edited')
        fields = dict(original['fields'], quantities=fields.get('quantities'))
    return header.validate_record(code, fields, original['fields'] if original else None)


def preview(session, source, events, code, fields):
    """
    Validate proposed fields and show the resulting record, without saving.

    Parameters
    ----------
    session, source, events
        See :func:`describe`.
    code : str
        Record number, ``'0001'`` to ``'0009'``.
    fields : dict or None
        Proposed values; ``None`` removes the record.

    Returns
    -------
    result : dict
        ``text`` (``None`` while there are errors), ``errors``, ``notices``, ``checks``.

    Raises
    ------
    ValueError
        When the record is unknown, or cannot be removed.
    """
    records, _, current, has_lr4000 = _load(session, source, events)
    clean, errors, notices = _validated(records, code, fields)
    text = None
    if clean is not None and not errors:
        original = records.get(code)
        try:
            text = header.format_record(code, clean, original['marker'] if original else None)
        except (ValueError, TypeError) as exc:
            errors = [dict(path='', message=str(exc))]
    proposed = {c: clean if c == code else current[c] for c in header.TITLES
                if (clean is not None if c == code else c in current)}
    checks = [] if errors else header.cross_checks(proposed, session.manifest['station'], has_lr4000)
    return dict(text=text, errors=errors, notices=notices, checks=checks)


def save(session, source, code, fields, *, operator,
         expected_revision, comment=''):
    """
    Validate a record and append it to the journal.

    Parameters
    ----------
    session, source
        See :func:`describe`.
    code : str
        Record number, ``'0001'`` to ``'0009'``.
    fields : dict or None
        New values; ``None`` removes the record.
    operator : str
        Author of the change.
    expected_revision : int
        Journal revision the operator was looking at.
    comment : str, optional
        Reason for the change.

    Returns
    -------
    event : dict
        Journal entry.

    Raises
    ------
    ValueError
        When a value does not respect the archive format.
    bsrn.review.session.NoChange
        When the record is identical to the current one.
    bsrn.review.session.Conflict
        When the journal changed in the meantime.
    """
    records, _, current, _ = _load(session, source, session.history())
    clean, errors, _ = _validated(records, code, fields)
    if errors:
        raise ValueError(f'LR{code}: ' + '; '.join(f"{e['path'] or 'record'} {e['message']}" for e in errors))
    if clean == current.get(code):
        raise NoChange('No change to this record')
    if clean is not None:
        original = records.get(code)
        header.format_record(code, clean, original['marker'] if original else None)
    return session.edit_header(code, clean, operator=operator, expected_revision=expected_revision, comment=comment)


def findings(session, source, events):
    """
    Metadata problems to confirm before publication.

    Parameters
    ----------
    session, source, events
        See :func:`describe`.

    Returns
    -------
    messages : list of str
        One message per unreadable record, invalid value or inconsistency.
    """
    result = describe(session, source, events)
    out = [f"LR{r['code']}: {r['error']}." for r in result['records'] if r['error']]
    for r in result['records']:
        if r['notices']:
            out.append(f"LR{r['code']}: " + '; '.join(f"{n['path']} {n['message']}" for n in r['notices']) + '.')
    return out + [f"LR{c['record']}: {c['message']}" for c in result['checks']]
