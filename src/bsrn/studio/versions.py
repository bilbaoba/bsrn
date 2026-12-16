"""Creation of the next data version of a reviewed station-month.

The new file holds the cleaned data and the edited metadata. It becomes a workspace of
its own, linked to the review it comes from, which is left unchanged.
"""
import numpy as np

from bsrn.review.session import utc


def _runs(mask):
    pos = np.flatnonzero(mask)
    return [[int(g[0]), int(g[-1])+1] for g in np.split(pos, np.flatnonzero(np.diff(pos) != 1)+1) if len(g)]


def carry_over(parent, events, child, *, operator, origin):
    """
    Copy the review of a version to the version created from it.

    Rejected data are already missing in the new file. Overrides and suspect flags are
    transferred, anomalies that the parent had too are marked reviewed, and the days
    validated in the parent are validated, unless they show a new anomaly.

    Parameters
    ----------
    parent : bsrn.review.ReviewSession
        Reviewed workspace.
    events : list of dict
        Journal of the parent.
    child : bsrn.review.ReviewSession
        New workspace, with an empty journal.
    operator : str
        Author of the new version.
    origin : dict
        Link to the parent: ``id``, ``version``, ``revision`` and ``dataset_id``.

    Returns
    -------
    result : dict
        ``cells`` transferred, ``days`` validated and ``to_review``: days with a new
        anomaly.
    """
    _, manual = parent._projection(events)
    plan = {}
    for v in child.variables:
        if v not in manual:
            continue
        for action in ('ACCEPT', 'SUSPECT'):
            chosen = manual[v].eq(action) & ~child._missing[v]
            if action == 'SUSPECT':
                chosen &= child._auto[v].ne('INVALID')
            runs = _runs(chosen.to_numpy())
            if runs:
                plan.setdefault(action, {})[v] = runs
    known, new_days = [], set()
    for q in child.queue(events=[]):
        if q['priority'] == 'missing':
            continue
        lo = child._raw.index.get_loc(utc(q['start']))
        where = slice(lo, lo+q['minutes'])
        same = all(f in parent.flags and not (child._qc_flags[f].iloc[where].eq(1)
                                              & parent._qc_flags[f].iloc[where].ne(1)).any() for f in q['flags'])
        if same:
            known.append(q['id'])
        else:
            new_days.add(q['day'])
    days = [d['day'] for d in parent.summary(events) if d['validated'] and d['day'] not in new_days]
    saved = child.inherit(plan, event_ids=known, days=days, operator=operator, evidence=origin,
                          comment=f"Carried over from v{origin['version']} at r{origin['revision']}.")
    return dict(cells=sum(e.get('affected_cells', 0) for e in saved), days=len(days), to_review=sorted(new_days))
