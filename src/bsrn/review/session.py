"""Local review journal; no web dependencies, no mutation of source measurements."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from importlib.metadata import version, PackageNotFoundError

import numpy as np
import pandas as pd

from collections import OrderedDict

from .missing import normalize_missing, applicable_flags
from .flags import VARIABLES, FLAG_TARGETS, FAMILIES, family, priority

REASONS = ('TRACKER_MALFUNCTION', 'INSTRUMENT_MALFUNCTION', 'MAINTENANCE', 'SHADING',
           'OBSTRUCTION', 'SOILING', 'ELECTRICAL_NOISE', 'TIMESTAMP_INCONSISTENCY',
           'CALIBRATION_ISSUE', 'NATURAL_VARIABILITY', 'UNEXPLAINED_ANOMALY', 'OTHER')
DECISIONS = ('ACCEPT', 'REJECT', 'SUSPECT', 'RESET', 'ANNOTATE')

class NoChange(ValueError):
    """A command would not change the review state."""


class Conflict(RuntimeError):
    """The caller's revision is stale."""


def utc(value):
    t = pd.Timestamp(value)
    if pd.isna(t) or t.tzinfo is None:
        raise ValueError('Explicit timezone required')
    return t.tz_convert('UTC')


def iso(t):
    return t.isoformat().replace('+00:00', 'Z')


def digest(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def package_version():
    try:
        return version('bsrn')
    except PackageNotFoundError:
        return 'uninstalled-development'


class ReviewSession:
    """A single UTC month, immutable snapshot and append-only SQLite journal.

    Automatic flags are interpreted exactly as upstream masking targets. All failed
    tests initially reject their target variables. An explicit ACCEPT can override
    that policy, but cannot restore a missing/nonfinite measurement.
    """
    @classmethod
    def create(cls, workspace, data, station_code, *, provenance=None, qc_mode='provided'):
        if not isinstance(data.index, pd.DatetimeIndex) or data.index.tz is None or data.empty:
            raise ValueError('Nonempty timezone-aware DatetimeIndex required')
        frame = data.copy(deep=True).sort_index()
        frame.index = frame.index.tz_convert('UTC')
        if frame.index.has_duplicates or not (frame.index == frame.index.floor('min')).all():
            raise ValueError('Unique minute-aligned timestamps required')
        start = frame.index[0].normalize().replace(day=1)
        end = start + pd.offsets.MonthBegin(1)
        if frame.index[-1] >= end:
            raise ValueError('One UTC calendar month per workspace')
        if frame.columns.has_duplicates or not all(isinstance(c, str) for c in frame.columns):
            raise ValueError('Unique string columns required')
        if any(c.startswith('review_') for c in frame.columns):
            raise ValueError('review_ column prefix is reserved')
        if not any(v in frame for v in VARIABLES):
            raise ValueError('No supported measurement columns')
        # Reject nonnumeric source columns rather than silently dropping metadata.
        for c in frame:
            frame[c] = pd.to_numeric(frame[c], errors='raise').astype(float)
        frame = normalize_missing(frame.reindex(pd.date_range(start, end, freq='min', inclusive='left')))
        for f in frame.columns.intersection(list(FLAG_TARGETS)):
            if not frame[f].dropna().isin([0, 1]).all():
                raise ValueError(f'Unsupported QC flag values: {f}')
        if qc_mode not in ('provided', 'upstream', 'demo', 'none'):
            raise ValueError('Unknown QC mode')
        if qc_mode in ('provided', 'upstream') and not any(f in frame for f in FLAG_TARGETS):
            raise ValueError('No standard QC flags; run upstream QC or explicitly use qc_mode=none')
        root = Path(workspace)
        root.mkdir(parents=True, exist_ok=False)
        np.savez_compressed(root / 'snapshot.npz', values=frame.to_numpy(dtype=np.float64))
        manifest = dict(schema=1, station=str(station_code).upper(), start=iso(start), end=iso(end),
                        columns=list(frame.columns), snapshot_sha256=digest(root / 'snapshot.npz'),
                        dataset_id=str(uuid.uuid4()), bsrn_version=package_version(), qc_mode=qc_mode,
                        provenance=provenance or {}, created_at=datetime.now(timezone.utc).isoformat())
        (root / 'manifest.json').write_text(json.dumps(manifest, indent=2, allow_nan=False), encoding='utf-8')
        # A connection's own context manager commits but leaves the file open.
        with closing(sqlite3.connect(str(root / 'review.sqlite'))) as db, db:
            db.executescript('''CREATE TABLE events (revision INTEGER PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TRIGGER immutable_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'immutable journal'); END;
                CREATE TRIGGER immutable_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'immutable journal'); END;
                CREATE TABLE metadata (dataset_id TEXT NOT NULL);''')
            db.execute('INSERT INTO metadata VALUES (?)', (manifest['dataset_id'],))
        return cls(root)

    def __init__(self, workspace):
        self.root = Path(workspace)
        self.manifest = json.loads((self.root / 'manifest.json').read_text(encoding='utf-8'))
        if self.manifest['schema'] != 1 or digest(self.root / 'snapshot.npz') != self.manifest['snapshot_sha256']:
            raise ValueError('Invalid or changed snapshot')
        idx = pd.date_range(utc(self.manifest['start']), utc(self.manifest['end']), freq='min', inclusive='left')
        with np.load(self.root / 'snapshot.npz', allow_pickle=False) as snapshot:
            self._raw = pd.DataFrame(snapshot['values'], index=idx, columns=self.manifest['columns'])
        self._raw = normalize_missing(self._raw)
        self.variables = [v for v in VARIABLES if v in self._raw]
        self.flags = [f for f in FLAG_TARGETS if f in self._raw]
        self._qc_flags = applicable_flags(self._raw, FLAG_TARGETS)
        self._auto = pd.DataFrame('GOOD', index=idx, columns=self.variables)
        for f in self.flags:
            for v in FLAG_TARGETS[f]:
                if v in self.variables:
                    self._auto.loc[self._qc_flags[f].eq(1), v] = 'INVALID'
        self._missing = ~np.isfinite(self._raw[self.variables])
        self._auto[self._missing] = 'MISSING'
        self._auto.loc[:, :] = self._auto.where(self._auto.ne('GOOD'), 'NOT_TESTED')
        for v in self.variables:
            fs = [f for f in self.flags if v in FLAG_TARGETS[f]]
            if fs:
                self._auto.loc[self._auto[v].eq('NOT_TESTED') & self._qc_flags[fs].notna().any(axis=1), v] = 'GOOD'
        self._projections = OrderedDict()
        with self._connect() as db:
            if db.execute('SELECT dataset_id FROM metadata').fetchone()[0] != self.manifest['dataset_id']:
                raise ValueError('Journal belongs to a different dataset')

    @classmethod
    def open(cls, workspace):
        return cls(workspace)

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(str(self.root / 'review.sqlite'), timeout=10)
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def raw_data(self):
        return self._raw.copy(deep=True)

    def flag_data(self):
        """Derived flags: NaN where required source measurements are missing."""
        return self._qc_flags.copy(deep=True)

    def history(self, revision=None):
        with self._connect() as db:
            return self._read(db, revision)

    @staticmethod
    def _read(db, revision=None):
        rows = db.execute('SELECT payload FROM events WHERE revision <= ? ORDER BY revision',
                          (revision if revision is not None else 2**63-1,))
        result = [json.loads(r[0]) for r in rows]
        if revision is not None and (not isinstance(revision, int) or revision < 0 or len(result) != revision):
            raise ValueError('Unknown revision')
        return result

    @staticmethod
    def _toggled(events):
        """Revision -> active, from UNDO/REDO only."""
        active = {}
        for e in events:
            if e['action'] in ('UNDO', 'REDO'):
                active[e['target']] = e['action'] == 'REDO'
            else:
                active[e['revision']] = True
        return active

    @classmethod
    def _active(cls, events):
        """Effective activity: an edited decision is superseded while its edit is not undone."""
        active = cls._toggled(events)
        for e in events:
            if e.get('replaces') and active.get(e['revision']):
                active[e['replaces']] = False
        return active

    def _positions(self, selection):
        if 'points' in selection:
            return self._raw.index.get_indexer([utc(t) for t in selection['points']])
        a, b = utc(selection['start']), utc(selection['end'])
        return np.arange(self._raw.index.searchsorted(a), self._raw.index.searchsorted(b))

    def _selection(self, selection):
        if not isinstance(selection, dict):
            raise ValueError('Selection required')
        vs = selection.get('variables', [])
        if not isinstance(vs, list) or not vs or not set(vs).issubset(self.variables):
            raise ValueError('Select supported variables')
        out = {'variables': sorted(set(vs))}
        lo, hi = utc(self.manifest['start']), utc(self.manifest['end'])
        if 'points' in selection:
            points = sorted(set(utc(t) for t in selection['points']))
            if not points or len(points) > len(self._raw) or any(t < lo or t >= hi or t != t.floor('min') for t in points):
                raise ValueError('Invalid exact points')
            out['points'] = [iso(t) for t in points]
        else:
            a, b = utc(selection['start']), utc(selection['end'])
            if not lo <= a < b <= hi or a != a.floor('min') or b != b.floor('min'):
                raise ValueError('Invalid half-open minute interval')
            out.update(start=iso(a), end=iso(b))
        return out

    def append(self, action, *, operator, expected_revision, selection=None, reason='', comment='', target=None, day=None, event_id=None, check_digest=None, review_origin=None, automatic_test=None, event_ids=None, replaces=None):
        """Append one command. ``replaces`` edits an active decision or note in place:
        the new decision is computed as if the edited one were absent, and the edited
        one stays superseded until the edit itself is undone."""
        action = str(action).upper()
        if not isinstance(operator, str) or not operator.strip() or len(operator) > 100:
            raise ValueError('Operator required')
        if not isinstance(comment, str) or len(comment) > 4000 or not isinstance(reason, str) or len(reason) > 100:
            raise ValueError('Invalid reason/comment')
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            events = self._read(db)
            rev = len(events)
            if expected_revision != rev:
                raise Conflict(f'Expected revision {expected_revision}; current revision {rev}')
            e = dict(revision=rev+1, action=action, operator=operator.strip(), reason=reason,
                     comment=comment, created_at=datetime.now(timezone.utc).isoformat())
            if review_origin not in (None, 'automatic', 'manual'):
                raise ValueError('Unknown review origin')
            if review_origin is not None:
                e['review_origin'] = review_origin
            inactive = ()
            if replaces is not None:
                editable = ('ACCEPT', 'REJECT', 'SUSPECT', 'ANNOTATE')
                if action not in editable or review_origin == 'automatic':
                    raise ValueError('Only a manual decision or note can be edited')
                if type(replaces) is not int or not 1 <= replaces <= rev or events[replaces-1]['action'] not in editable:
                    raise ValueError('Invalid edited revision')
                if not self._active(events).get(replaces):
                    raise ValueError('The edited decision is no longer active')
                old = events[replaces-1]
                if (old['action'], old.get('selection'), old.get('reason', ''), old.get('comment', '')) == (
                        action, self._selection(selection), reason, comment):
                    raise NoChange('No change to the edited decision')
                e['replaces'] = replaces
                inactive = (replaces,)
            if action in DECISIONS:
                sel = self._selection(selection)
                if action in ('ACCEPT', 'REJECT', 'SUSPECT') and not reason.strip():
                    raise ValueError('Reason required for scientific decisions')
                e['selection'] = sel
                pos = self._positions(sel)
                auto_scope = None
                if review_origin == 'automatic':
                    event = next((q for q in self.queue(events=events) if q['id'] == event_id), None)
                    if not event or event['priority'] == 'missing':
                        raise ValueError('Select an automatic QC event (not a source gap)')
                    if automatic_test is not None and automatic_test not in event['flags']:
                        raise ValueError('Test does not belong to selected event')
                    if action not in ('ACCEPT','REJECT','RESET'):
                        raise ValueError('Automatic mode supports override, confirmation and restore only')
                    lo, hi = self._raw.index.searchsorted([utc(event['start']),utc(event['end'])])
                    if not len(pos) or (pos < lo).any() or (pos >= hi).any():
                        raise ValueError('Selection outside automatic event')
                    auto_scope = [automatic_test] if automatic_test else event['flags']
                    e['automatic_event_id'] = event_id
                    e['automatic_tests'] = auto_scope
                if action == 'ANNOTATE':
                    if not comment.strip():
                        raise ValueError('Annotation requires a comment')
                    e['affected_cells'] = len(pos)*len(sel['variables'])
                else:
                    state, manual = self._projection(events, inactive)
                    changes = {}
                    for v in sel['variables']:
                        eligible = ~self._missing[v].iloc[pos].to_numpy()
                        if auto_scope is not None:
                            fs = [f for f in auto_scope if v in FLAG_TARGETS[f]]
                            eligible &= self._qc_flags[fs].iloc[pos].eq(1).any(axis=1).to_numpy() if fs else False
                        previous = manual[v].iloc[pos].to_numpy()
                        eligible &= previous != ('' if action == 'RESET' else action)
                        if action == 'SUSPECT':
                            eligible &= state[v].iloc[pos].to_numpy() != 'INVALID'
                        selected = pos[eligible]
                        if len(selected):
                            runs = np.split(selected, np.flatnonzero(np.diff(selected) != 1)+1)
                            changes[v] = [[int(r[0]), int(r[-1])+1] for r in runs]
                    if not changes:
                        raise NoChange('No change: selection already has this decision, or no eligible measurements')
                    e['changes'] = changes
                    e['affected_cells'] = sum(b-a for runs in changes.values() for a,b in runs)
            elif action in ('UNDO', 'REDO'):
                if not isinstance(target, int) or not 1 <= target <= rev or events[target-1]['action'] in ('UNDO', 'REDO'):
                    raise ValueError('Invalid target revision')
                if self._active(events)[target] != (action == 'UNDO'):
                    raise ValueError('Target already in requested state')
                if action == 'REDO' and self._toggled(events)[target]:
                    raise ValueError('This decision was edited; undo the edit to restore it')
                e['target'] = target
            elif action in ('VALIDATE_DAY', 'REOPEN_DAY'):
                d = utc(str(day)+'T00:00:00Z')
                if d not in self._raw.index:
                    raise ValueError('Day outside workspace')
                validated = next(x['validated'] for x in self.summary(events) if x['day'] == day)
                if validated == (action == 'VALIDATE_DAY'):
                    raise NoChange('Day already in requested state')
                if action == 'VALIDATE_DAY' and any(x['status'] != 'REVIEWED' and x['priority'] != 'missing' for x in self.queue(events=events) if x['day'] == day):
                    raise ValueError('Resolve outstanding anomalies before validating the day')
                e['day'] = day
            elif action in ('DEFER', 'REVIEW_EVENT', 'REOPEN_EVENT', 'INVESTIGATE_EVENT'):
                q = next((x for x in self.queue(events=events) if x['id'] == event_id), None)
                if q is None:
                    raise ValueError('Unknown anomaly')
                desired = {'DEFER':'DEFERRED','REVIEW_EVENT':'REVIEWED','REOPEN_EVENT':'PENDING','INVESTIGATE_EVENT':'INVESTIGATING'}[action]
                if q['status'] == desired:
                    raise NoChange('Event already in requested state')
                e['event_id'] = event_id
            elif action == 'REVIEW_EVENTS':
                if not isinstance(event_ids,list) or not event_ids or len(event_ids)>500 or not all(isinstance(k,str) for k in event_ids) or len(set(event_ids))!=len(event_ids):
                    raise ValueError('Select 1–500 distinct events')
                queue = {q['id']:q for q in self.queue(events=events)}
                if any(k not in queue for k in event_ids):
                    raise ValueError('Unknown anomaly')
                remaining = [k for k in event_ids if queue[k]['status']!='REVIEWED']
                if not remaining: raise NoChange('All selected events already reviewed')
                if not comment.strip(): raise ValueError('Batch review requires a comment')
                e['event_ids'] = remaining
                e['review_origin'] = 'automatic'
            elif action == 'ACK_FINAL_CHECK':
                # Called by the final-check service after verifying the exact warning set.
                if not comment.strip() or not isinstance(check_digest, str) or len(check_digest) != 64 or any(c not in '0123456789abcdef' for c in check_digest):
                    raise ValueError('Final check acknowledgement requires a justification and evidence digest')
                if events and events[-1]['action'] == action and events[-1].get('check_digest') == check_digest:
                    raise NoChange('Final check already acknowledged')
                e['check_digest'] = check_digest
            else:
                raise ValueError('Unknown action')
            db.execute('INSERT INTO events VALUES (?,?)', (e['revision'], json.dumps(e, allow_nan=False)))
        return e

    def _plan_changes(self, events, plan):
        """Cells changed by a transfer plan; raises when the target is not eligible."""
        state,manual=self._projection(events); changes={}
        for action,variables in plan.items():
            if action not in ('ACCEPT','REJECT','SUSPECT'): raise ValueError('Invalid transfer action')
            for v,runs in variables.items():
                if v not in self.variables: raise ValueError('Invalid transfer variable')
                for a,b in runs:
                    if not 0<=a<b<=len(state) or self._missing[v].iloc[a:b].any() or manual[v].iloc[a:b].ne('').any():
                        raise Conflict('Target selection no longer eligible')
                    if action=='SUSPECT' and state[v].iloc[a:b].eq('INVALID').any(): raise Conflict('Target contains rejected cells')
                    changes.setdefault(v,[]).append([a,b])
        return changes

    def transfer(self, plan, *, operator, expected_revision, evidence):
        """Append a verified migration as one reversible transaction (internal service)."""
        if not isinstance(operator,str) or not operator.strip() or len(operator)>100:
            raise ValueError('Operator required')
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            events=self._read(db); rev=len(events)
            if rev!=expected_revision: raise Conflict('Target revision changed; preview again')
            changes=self._plan_changes(events,plan)
            if not changes: raise NoChange('No compatible decisions')
            e=dict(revision=rev+1,action='TRANSFER',operator=operator.strip(),reason='VERSION_TRANSFER',comment=f"Compatible effective manual decisions from {evidence['source_id']} at r{evidence['source_revision']}; event dispositions and day approvals not copied.",created_at=datetime.now(timezone.utc).isoformat(),selection=dict(start=self.manifest['start'],end=self.manifest['end'],variables=sorted(changes)),changes=changes,transfers=plan,provenance=evidence,affected_cells=sum(b-a for runs in changes.values() for a,b in runs))
            db.execute('INSERT INTO events VALUES (?,?)',(rev+1,json.dumps(e,allow_nan=False)))
        return e

    def edit_header(self, record, fields, *, operator,
                    expected_revision, comment=''):
        """Append the new content of one metadata record (internal service: the caller
        validates it against the archive format). ``fields=None`` removes the record."""
        if not isinstance(operator, str) or not operator.strip() or len(operator) > 100:
            raise ValueError('Operator required')
        if not isinstance(comment, str) or len(comment) > 4000:
            raise ValueError('Invalid comment')
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            rev = len(self._read(db))
            if expected_revision != rev:
                raise Conflict(f'Expected revision {expected_revision}; current revision {rev}')
            e = dict(revision=rev+1, action='METADATA', record=record, fields=fields, operator=operator.strip(),
                     reason='', comment=comment.strip(), created_at=datetime.now(timezone.utc).isoformat())
            db.execute('INSERT INTO events VALUES (?,?)', (rev+1, json.dumps(e, allow_nan=False)))
        return e

    def header_edits(self, events=None):
        """Metadata records changed by the journal: record number to fields, or None if removed."""
        events = self.history() if events is None else events
        active = self._active(events)
        return {e['record']: e['fields'] for e in events if e['action'] == 'METADATA' and active.get(e['revision'])}

    def inherit(self, plan, *, event_ids, days, operator, evidence, comment):
        """Start the journal of a new version from the review of its parent (internal
        service), as ordinary reversible entries. The journal must be empty."""
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if self._read(db):
                raise Conflict('The new version already has a review')
            entries = []
            if plan:
                changes = self._plan_changes([], plan)
                entries.append(dict(action='TRANSFER', reason='NEW_VERSION', changes=changes, transfers=plan, provenance=evidence,
                                    selection=dict(start=self.manifest['start'], end=self.manifest['end'], variables=sorted(changes)),
                                    affected_cells=sum(b-a for runs in changes.values() for a, b in runs)))
            entries += [dict(action='REVIEW_EVENTS', event_ids=event_ids[i:i+500], review_origin='automatic')
                        for i in range(0, len(event_ids), 500)]
            entries += [dict(action='VALIDATE_DAY', day=d) for d in days]
            now = datetime.now(timezone.utc).isoformat()
            entries = [dict(dict(reason='', comment=comment, operator=operator, created_at=now, revision=i+1), **e)
                       for i, e in enumerate(entries)]
            db.executemany('INSERT INTO events VALUES (?,?)', [(e['revision'], json.dumps(e, allow_nan=False)) for e in entries])
        return entries

    def _projection(self, events, inactive=()):
        """(state, manual) at the end of ``events``; read-only cached frames."""
        return self._replay(events, inactive)[:2]

    def _replay(self, events, inactive=()):
        # The journal is append-only: a prefix length and its last event identify
        # the replayed state. Callers must treat the cached frames as read-only.
        key = (len(events), json.dumps(events[-1], sort_keys=True) if events else '', tuple(sorted(inactive)))
        hit = self._projections.get(key)
        if hit is not None:
            self._projections.move_to_end(key)
            return hit
        result = self._compute_projection(events, set(inactive))
        self._projections[key] = result
        while len(self._projections) > 4:
            self._projections.popitem(last=False)
        return result

    def _compute_projection(self, events, inactive):
        state = self._auto.copy()
        manual = pd.DataFrame('', index=state.index, columns=state.columns)
        # Revision whose decision currently defines each manual cell (0 = none).
        owner = np.zeros(state.shape, dtype=np.int64)
        active = self._active(events)
        for r in inactive:
            active[r] = False
        for e in events:
            a = e['action']
            if active.get(e['revision']) and a=='TRANSFER':
                for decision,variables in e['transfers'].items():
                    for v,runs in variables.items():
                        for lo,hi in runs:
                            col=state.columns.get_loc(v)
                            state.iloc[lo:hi,col]={'ACCEPT':'GOOD','REJECT':'INVALID','SUSPECT':'SUSPECT'}[decision]
                            manual.iloc[lo:hi,col]=decision
                            owner[lo:hi,col]=e['revision']
                continue
            if not active.get(e['revision']) or a not in DECISIONS or a == 'ANNOTATE':
                continue
            sel = e['selection']; pos = self._positions(sel); vs = sel['variables']
            for v in vs:
                if 'changes' in e:
                    runs = e['changes'].get(v, [])
                    if not runs:
                        continue
                    pos = np.concatenate([np.arange(a,b) for a,b in runs])
                col = state.columns.get_loc(v)
                if a == 'RESET':
                    state.iloc[pos, col] = self._auto.iloc[pos, col].to_numpy()
                elif a == 'SUSPECT':
                    # Only explicit ACCEPT may reinstate rejected data.
                    state.iloc[pos, col] = np.where(state.iloc[pos, col].eq('INVALID'), 'INVALID', 'SUSPECT')
                else:
                    state.iloc[pos, col] = {'ACCEPT':'GOOD','REJECT':'INVALID'}[a]
                manual.iloc[pos, col] = '' if a == 'RESET' else a
                owner[pos, col] = 0 if a == 'RESET' else e['revision']
        state[self._missing] = 'MISSING'
        manual[self._missing] = ''
        owner[self._missing.to_numpy()] = 0
        return state, manual, owner

    def states(self, revision=None):
        return self._projection(self.history(revision))[0].copy()

    def manual_flags(self, events=None, *, day=None):
        """Active human decisions and notes, as an editable ledger.

        Each entry is one journal revision with the cells it still defines (a later
        overlapping decision takes ownership of shared cells). Notes have no cells.
        ``day`` (YYYY-MM-DD) keeps entries intersecting that UTC day.
        """
        events = self.history() if events is None else events
        _, _, owner = self._replay(events)
        active = self._active(events)
        index = self._raw.index
        lo = hi = None
        if day is not None:
            lo = int(index.searchsorted(utc(day+'T00:00:00Z'))); hi = lo + 1440
        out = []
        for e in events:
            a = e['action']
            if not active.get(e['revision']) or a not in ('ACCEPT', 'REJECT', 'SUSPECT', 'ANNOTATE', 'TRANSFER'):
                continue
            entry = dict(revision=e['revision'], action=a, operator=e['operator'], created_at=e['created_at'],
                         reason=e.get('reason', ''), comment=e.get('comment', ''),
                         origin='transfer' if a == 'TRANSFER' else e.get('review_origin') or 'legacy',
                         replaces=e.get('replaces'), automatic_tests=e.get('automatic_tests'))
            if a == 'ANNOTATE':
                pos = self._positions(e['selection'])
                if not len(pos) or (day is not None and not ((pos >= lo) & (pos < hi)).any()):
                    continue
                entry.update(variables=e['selection']['variables'], cells=0, runs={},
                             start=iso(index[pos.min()]), end=iso(index[pos.max()]+pd.Timedelta(minutes=1)),
                             selection=e['selection'])
                out.append(entry)
                continue
            runs = {}; cells = 0
            for j, v in enumerate(self.variables):
                pos = np.flatnonzero(owner[:, j] == e['revision'])
                if day is not None:
                    pos = pos[(pos >= lo) & (pos < hi)]
                cells += len(pos)
                if len(pos):
                    split = np.split(pos, np.flatnonzero(np.diff(pos) != 1)+1)
                    runs[v] = [[iso(index[r[0]]), iso(index[r[-1]]+pd.Timedelta(minutes=1))] for r in split]
            if not runs:
                continue
            starts = [r[0] for rs in runs.values() for r in rs]; ends = [r[1] for rs in runs.values() for r in rs]
            entry.update(variables=sorted(runs), runs=runs, start=min(starts), end=max(ends),
                         cells=int(cells),
                         selection=e.get('selection'))
            out.append(entry)
        return out

    def effective_data(self, revision=None, *, include_review=True):
        return self._effective(self.history(revision), include_review)

    def _effective(self, events, include_review=True):
        state, manual = self._projection(events)
        df = self._raw.copy()
        for v in self.variables:
            mask = state[v].isin(['INVALID','MISSING'])
            for c in (v, v+'_avg', v+'_min', v+'_max', v+'_std'):
                if c in df:
                    df.loc[mask, c] = np.nan
            if include_review:
                df['review_'+v] = state[v]
                df['review_manual_'+v] = manual[v]
        return df

    def to_lr0100(self, revision=None):
        from .adapters import lr0100
        return lr0100(self, revision)

    def queue(self, revision=None, *, events=None):
        events = self.history(revision) if events is None else events
        active = self._active(events)
        disposition = {}
        for e in events:
            if not active.get(e['revision']): continue
            if e['action'] == 'REVIEW_EVENTS':
                disposition.update({k:'REVIEW_EVENT' for k in e['event_ids']})
            elif e['action'] in ('DEFER','REVIEW_EVENT','REOPEN_EVENT','INVESTIGATE_EVENT'):
                disposition[e['event_id']] = e['action']
        if hasattr(self, '_queue_geometry'):
            return [dict(q, flags=list(q['flags']), variables=list(q['variables']),
                         status={'DEFER':'DEFERRED','REVIEW_EVENT':'REVIEWED','INVESTIGATE_EVENT':'INVESTIGATING'}.get(disposition.get(q['id']),'PENDING')) for q in self._queue_geometry]
        # Contiguous failed minutes (any standard flag), split at midnight.
        mask = self._qc_flags[self.flags].eq(1).any(axis=1).to_numpy() if self.flags else np.zeros(len(self._raw), bool)
        positions = np.flatnonzero(mask)
        groups = np.split(positions, np.where((np.diff(positions) != 1) | (positions[1:]//1440 != positions[:-1]//1440))[0]+1)
        out = []
        for g in groups:
            if not len(g): continue
            fs = [f for f in self.flags if self._qc_flags[f].iloc[g].eq(1).any()]
            key = f'{g[0]}-{g[-1]}'
            vs = sorted({v for f in fs for v in FLAG_TARGETS[f] if v in self.variables})
            out.append(dict(id=key, day=str(self._raw.index[g[0]].date()), start=iso(self._raw.index[g[0]]),
                            end=iso(self._raw.index[g[-1]]+pd.Timedelta(minutes=1)), flags=fs, variables=vs,
                            minutes=len(g), priority=priority(fs),
                            status={'DEFER':'DEFERRED','REVIEW_EVENT':'REVIEWED','INVESTIGATE_EVENT':'INVESTIGATING'}.get(disposition.get(key),'PENDING')))
        # Missing intervals are informational, independently reviewable; they never
        # require a rejection or block a previously validated day. Keep existing
        # automatic event IDs and order so old journals remain replayable.
        for v in self.variables:
            pos = np.flatnonzero(self._missing[v].to_numpy())
            for g in np.split(pos, np.flatnonzero((np.diff(pos)!=1) | (pos[1:]//1440 != pos[:-1]//1440))+1):
                if not len(g): continue
                key = f'missing:{v}:{g[0]}-{g[-1]}'
                out.append(dict(id=key, day=str(self._raw.index[g[0]].date()), start=iso(self._raw.index[g[0]]),
                                end=iso(self._raw.index[g[-1]]+pd.Timedelta(minutes=1)), flags=[], variables=[v],
                                minutes=len(g), priority='missing', status={'DEFER':'DEFERRED','REVIEW_EVENT':'REVIEWED','INVESTIGATE_EVENT':'INVESTIGATING'}.get(disposition.get(key),'PENDING')))
        # Observed GHI during the interval is a prioritization proxy, not
        # an estimate of irradiation loss or the validity of any component.
        if 'ghi' in self._raw:
            vals=self._raw['ghi'].to_numpy()
            for e in out:
                start=self._raw.index.get_loc(utc(e['start']))
                observed=vals[start:start+e['minutes']]
                e['observed_ghi_wh_m2']=float(np.nansum(observed)/60) if np.isfinite(observed).any() else None
        self._queue_geometry = tuple(dict(q, flags=list(q['flags']), variables=list(q['variables'])) for q in out)
        return out

    def monthly_quality(self, events=None):
        """Daily counts, not counts of grouped events. Denominator = UTC minutes."""
        events = self.history() if events is None else events
        state, manual = self._projection(events)
        days = self._raw.index.normalize()
        groups = {name: [f for f in self.flags if family(f) == name] for name in FAMILIES}
        groups = {name: fs for name, fs in groups.items() if fs}
        def counts(mask):
            return mask.groupby(days).sum().astype(int).tolist()
        def flags_row(name, fs):
            frame = self._qc_flags[fs]
            return dict(name=name, kind='flag', counts=counts(frame.eq(1).any(axis=1)),
                        available=counts(frame.notna().any(axis=1)))
        rows = [flags_row(name,fs) for name,fs in groups.items()]
        tests = [flags_row(f,[f]) for f in self.flags]
        for v in self.variables:
            rows.append(dict(name=v, kind='missing', counts=counts(self._missing[v])))
            stat_cols = [v+'_'+s for s in ('min','max','std') if v+'_'+s in self._raw]
            if stat_cols:
                partial = self._raw[stat_cols].isna().any(axis=1) & ~self._missing[v]
                if partial.any():
                    rows.append(dict(name=v, kind='partial', counts=counts(partial)))
        for action, kind in [('REJECT','reject'),('ACCEPT','accept'),('SUSPECT','suspect')]:
            rows.append(dict(name=action, kind=kind, counts=counts(manual.eq(action).any(axis=1))))
        # Condensed groups: unique minutes with any missing component / any human decision.
        groups = dict(missing=counts(self._missing.any(axis=1)), manual=counts(manual.ne('').any(axis=1)))
        return dict(days=[str(d.date()) for d in days.unique()], minutes=counts(pd.Series(True,index=self._raw.index)), rows=rows, tests=tests, groups=groups)

    def summary(self, events=None):
        events = self.history() if events is None else events
        active = self._active(events); state, _ = self._projection(events)
        queue = self.queue(events=events); validated = {}
        # Recompute day status from the journal, including targeted reversal.
        last_edit = {}; day_actions = {}
        queue_days = {q['id']: q['day'] for q in queue if q['priority'] != 'missing'}
        for e in events:
            a = e['action']; base = events[e['target']-1] if a in ('UNDO','REDO') else e
            if base['action'] in ('VALIDATE_DAY','REOPEN_DAY'):
                day_actions.setdefault(base['day'], {})[base['revision']] = (
                    e['revision'], base['action'], active.get(base['revision']))
                continue
            days = []
            if 'selection' in base and base['action'] != 'ANNOTATE':
                positions = (np.concatenate([np.arange(a,b) for runs in base['changes'].values() for a,b in runs])
                             if 'changes' in base else self._positions(base['selection']))
                days = set(self._raw.index[positions].strftime('%Y-%m-%d'))
            elif base['action'] == 'REVIEW_EVENTS':
                days = {queue_days[k] for k in base['event_ids'] if k in queue_days}
            elif 'event_id' in base and base['event_id'] in queue_days:
                days = [queue_days[base['event_id']]]
            for d in days: last_edit[d] = e['revision']
        for d, actions in day_actions.items():
            candidates = [x for x in actions.values() if x[2]]
            if candidates:
                rev, a, _ = max(candidates)
                validated[d] = a == 'VALIDATE_DAY' and rev > last_edit.get(d,0) and not any(q['day']==d and q['status']!='REVIEWED' and q['priority']!='missing' for q in queue)
        result = []
        for day, frame in state.groupby(state.index.normalize()):
            d = str(day.date()); q = [x for x in queue if x['day']==d]
            result.append(dict(day=d, validated=validated.get(d,False), pending=sum(x['status']!='REVIEWED' and x['priority']!='missing' for x in q),
                               events=len(q), availability=float((frame!='MISSING').to_numpy().mean()),
                               rejected=int(frame.eq('INVALID').to_numpy().sum()),
                               missing=int(frame.eq('MISSING').to_numpy().sum()),
                               missing_by_variable={v:int(frame[v].eq('MISSING').sum()) for v in self.variables}))
        return result
