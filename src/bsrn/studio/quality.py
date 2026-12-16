"""Revision-pinned monthly statistics and publication readiness checks.

Counts are measurement cells (one component at one minute), except explicitly
labelled unique minutes or events. No gap filling or scientific certification.
"""
import hashlib
import json

import numpy as np
import pandas as pd

from bsrn.review.session import FLAG_TARGETS, digest, package_version
from bsrn.review.missing import applicable_flags, missing_codes

RADIATION = {'ghi', 'bni', 'dhi', 'lwd', 'swu', 'lwu', 'net'}


def component_stats(raw, auto, effective, manual):
    out = []
    for v in raw:
        source, automatic, final = raw[v], auto[v], effective[v]
        present = source.notna()
        count = int(present.sum())
        n = len(source)
        entry = dict(variable=v, expected=n, present=count,
                     missing=n-count, auto_retained=int(automatic.notna().sum()),
                     retained=int(final.notna().sum()),
                     manual_rejected=int(manual[v].eq('REJECT').sum()),
                     manual_accepted=int(manual[v].eq('ACCEPT').sum()),
                     suspect=int(manual[v].eq('SUSPECT').sum()))
        # The mean and partial energy use each layer's available samples;
        # they are not comparable estimates of full-day/month irradiation.
        for name, series in [('raw', source), ('auto', automatic), ('effective', final)]:
            entry[name+'_mean'] = float(series.mean()) if series.notna().any() else None
            if v in RADIATION:
                entry[name+'_observed_wh_m2'] = float(series.sum()/60) if series.notna().any() else None
        out.append(entry)
    return out


def monthly_overview(session, events):
    raw = session._raw[session.variables]
    auto = raw.mask(session._auto.eq('INVALID') | session._auto.eq('MISSING'))
    states, manual = session._projection(events)
    effective = raw.mask(states.isin(['INVALID', 'MISSING']))
    components = component_stats(raw, auto, effective, manual)
    days = session.summary(events)
    queue = session.queue(events=events)
    active = session._active(events)
    flag_counts = [{'flag': f, 'failed_minutes': int(session._qc_flags[f].eq(1).sum()),
                    'usable_minutes': int(session._qc_flags[f].notna().sum())} for f in session.flags]
    expected = raw.size
    present = sum(c['present'] for c in components)
    daily = []
    for d, group in raw.groupby(raw.index.normalize()):
        ix = group.index
        row=dict(day=str(d.date()), expected=group.size,
                          present=int(group.notna().to_numpy().sum()),
                          auto_retained=int(auto.loc[ix].notna().to_numpy().sum()),
                          retained=int(effective.loc[ix].notna().to_numpy().sum()),
                          manual_rejected=int(manual.loc[ix].eq('REJECT').to_numpy().sum()))
        if 'ghi' in raw:
            for name, layer in [('raw',raw),('auto',auto),('effective',effective)]:
                g=layer.loc[ix,'ghi']; row[name+'_ghi_wh_m2']=float(g.sum()/60) if g.notna().any() else None
                row[name+'_ghi_minutes']=int(g.notna().sum())
        daily.append(row)
    return dict(revision=len(events), expected=expected, present=present,
                auto_retained=sum(c['auto_retained'] for c in components), retained=sum(c['retained'] for c in components),
                manual_rejected=sum(c['manual_rejected'] for c in components),
                manual_accepted=sum(c['manual_accepted'] for c in components),
                suspect=sum(c['suspect'] for c in components),
                validated_days=sum(d['validated'] for d in days), total_days=len(days),
                open_events=sum(q['status']!='REVIEWED' and q['priority']!='missing' for q in queue),
                critical_events=sum(q['status']!='REVIEWED' and q['priority']=='critical' for q in queue),
                missing_events=sum(q['status']!='REVIEWED' and q['priority']=='missing' for q in queue),
                active_actions=sum(active.values()), components=components, daily=daily, flags=flag_counts,
                days=days)


def post_qc(session, events):
    """Re-evaluate retained values with the imported QC configuration, if available."""
    if session.manifest['qc_mode'] != 'upstream':
        return None, 'No reproducible upstream QC configuration (demo / legacy / provided flags).'
    from bsrn.qc.wrapper import run_qc
    from bsrn.review.adapters import TESTS
    prov = session.manifest['provenance']
    frame = session._effective(events, include_review=False).drop(columns=session.flags)
    tests = tuple(prov.get('tests', TESTS))
    out = run_qc(frame, station_code=session.manifest['station'], tests=tests,
                 lat=prov.get('lat'), lon=prov.get('lon'), elev=prov.get('elev'))
    flags = applicable_flags(out, FLAG_TARGETS)
    if not len(flags.columns) or not flags.notna().any().any():
        return None, 'No usable post-QC inputs.'
    counts = {f: int(flags[f].eq(1).sum()) for f in flags if flags[f].eq(1).any()}
    return counts, f'{int(flags.eq(1).any(axis=1).sum())} unique minutes with retained-data failures; {package_version()}.'


def final_check(session, events, source=None):
    """Return a checklist and (when possible) the validated uncompressed archive.

    Source is a callable returning verified (metadata, bytes). A structural error
    cannot be waived. Scientific warnings require a reason at the exact revision.
    Legacy workspaces have no archive and cannot be certified as station-to-archive.
    """
    from . import archives
    from .metadata import findings as metadata_findings
    checks = []
    def add(code, name, status, detail):
        checks.append(dict(code=code, name=name, status=status, detail=str(detail)))
    def attempt(code, name, fn):
        try:
            value = fn()
            add(code, name, 'pass', 'Verified')
            return value
        except Exception as exc:
            add(code, name, 'block', str(exc)[:1000])
            return None
    try: intact=digest(session.root/'snapshot.npz') == session.manifest['snapshot_sha256']
    except OSError: intact=False
    if intact:
        add('snapshot','Immutable snapshot integrity','pass','SHA-256 verified')
    else:
        add('snapshot','Immutable snapshot integrity','block','Snapshot hash differs')
    attached = attempt('source','Original archive integrity',source) if source else None
    if source is None:
        add('source','Original archive integrity','na','No original BSRN archive attached.')
    source_info = None
    if attached:
        meta, payload = attached
        source_info = attempt('metadata','Station metadata and archive structure',lambda: archives.read_dataset(meta['filename'], archives.unpack(meta['filename'], payload))[1])
        if source_info and not source_info.get('station_number_verified'):
            add('station_registry','Station directory cross-check','warning','Station number not independently verified in upstream registry.')
    else:
        add('metadata','Station metadata and archive structure','na','Source unavailable')
    if source_info:
        try:
            problems = metadata_findings(session, source, events)
            add('header','Metadata records (LR0001–LR0009)','warning' if problems else 'pass',' '.join(problems) or 'Consistent.')
        except ValueError as exc:
            add('header','Metadata records (LR0001–LR0009)','block',exc)
    expected = pd.date_range(session.manifest['start'], session.manifest['end'], freq='min', inclusive='left')
    add('grid','Complete monthly UTC grid','pass' if expected.equals(session._raw.index) else 'block',f'{len(session._raw)} minute rows')
    effective = session._effective(events, include_review=False)
    codes = missing_codes()
    bad = [v for v in effective if v in codes and (effective[v].eq(codes[v]).any() or np.isinf(effective[v]).any())]
    add('missing','Internal missing-value representation','block' if bad else 'pass', ', '.join(bad) if bad else 'Missing values normalized; archive encoding checked by round-trip.')
    days = session.summary(events); n=sum(d['validated'] for d in days)
    add('days','All UTC days reviewed','pass' if n==len(days) else 'block',f'{n}/{len(days)} validated')
    q = [q for q in session.queue(events=events) if q['priority']!='missing' and q['status']!='REVIEWED']
    add('events','Outstanding automatic anomalies','block' if q else 'pass',f'{len(q)} unresolved ({sum(x["priority"]=="critical" for x in q)} high priority); missing intervals are informational.')
    try:
        remaining, msg = post_qc(session, events)
        add('post_qc','Post-QC retained-data tests','warning' if remaining is None or remaining else 'pass',msg + (' '+json.dumps(remaining,sort_keys=True) if remaining else ''))
    except Exception as exc:
        add('post_qc','Post-QC retained-data tests','warning','Could not rerun upstream QC: '+str(exc)[:500])
    original_version=session.manifest.get('bsrn_version')
    if session.manifest['qc_mode']=='upstream' and original_version!=package_version():
        add('qc_version','QC version consistency','warning',f'Imported with {original_version}; now {package_version()}.')
    archive = None
    if attached and source_info is not None:
        meta,payload=attached
        archive=attempt('roundtrip','Clean archive round-trip',lambda: archives.clean_archive(session,meta['filename'],payload,len(events),compressed=False))
    else:
        add('roundtrip','Clean archive round-trip','na','Source unavailable or invalid')
    # The digest identifies the warning evidence, not the revision number. The
    # acknowledgement itself creates exactly one new revision; all later edits
    # invalidate it. Include current upstream version and dataset identity.
    warnings=[x for x in checks if x['status']=='warning']
    evidence=json.dumps(dict(dataset=session.manifest['dataset_id'], engine=package_version(), warnings=warnings),sort_keys=True)
    check_digest=hashlib.sha256(evidence.encode()).hexdigest()
    last=events[-1] if events else {}
    acknowledged=bool(warnings and last.get('action')=='ACK_FINAL_CHECK' and last.get('check_digest')==check_digest)
    blocked=any(x['status']=='block' for x in checks)
    return dict(revision=len(events), checks=checks, blocked=blocked, warnings=len(warnings),
                acknowledged=acknowledged, acknowledgement=last if acknowledged else None,
                check_digest=check_digest, archive_available=bool(attached),
                source_version=source_info.get('source_version') if source_info else None,
                ready=not blocked and (not warnings or acknowledged),
                archive_ready=archive is not None and not blocked and (not warnings or acknowledged)), archive
