"""Adapters for the upstream BSRNDataset API (0.2.1)."""
import numpy as np
import pandas as pd
from .session import ReviewSession, VARIABLES

TESTS = ('ppl', 'erl', 'closure', 'diff_ratio', 'k_index', 'tracker')


def from_dataset(dataset, workspace, *, tests=TESTS, clear_sky=None):
    """Use a fresh LR0100-derived frame, never a possibly masked dataset cache."""
    if dataset.resolution != 1:
        raise ValueError('Only one-minute datasets are supported')
    ds = dataset.model_copy(deep=True)
    ds._df_cache = None
    # The archive reader can expose numeric missing sentinels. Convert field by
    # field before QC (negative valid irradiance must not be discarded).
    from bsrn.archive import LR_SPECS
    for record, code in ((ds.lr0100, 'LR0100'), (ds.lr0300, 'LR0300')):
        if record is None: continue
        for field, spec in LR_SPECS[code].items():
            value = getattr(record, field, None)
            if field == 'yearMonth' or value is None: continue
            arr = np.asarray(value, dtype=float).copy()
            missing = spec.get('missing')
            if missing is not None: arr[arr == float(missing)] = np.nan
            arr[~np.isfinite(arr)] = np.nan
            setattr(record, field, arr)
    ds.solpos()
    if clear_sky:
        ds.clear_sky(model=clear_sky)
    ds.qc_test(tests=tests)
    frame = ds.data(include=['lr0300']).copy()
    for record, variables in ((ds.lr0100, VARIABLES[:4]), (ds.lr0300, ('swu','lwu','net'))):
        if record is None: continue
        for v in variables:
            for stat in ('avg','min','max','std'):
                c = v+'_'+stat
                values = getattr(record, c, None)
                if values is not None:
                    frame[c] = np.asarray(values, dtype=float)
    return ReviewSession.create(workspace, frame, ds.station_code, qc_mode='upstream',
        provenance=dict(tests=list(tests), clear_sky=clear_sky, lat=ds.lat, lon=ds.lon, elev=ds.elev))


def lr0100(session, revision=None):
    """Construct an upstream LR0100 record. No missing statistics are invented."""
    from bsrn.archive import LR0100
    df = session.effective_data(revision, include_review=False)
    fields = {'yearMonth': session.manifest['start'][:7]}
    for v in VARIABLES[:4]:
        for stat in ('avg','min','max','std'):
            c = v+'_'+stat
            if c in df: fields[c] = df[c].to_numpy(copy=True)
            elif stat == 'avg' and v in df: fields[c] = df[v].to_numpy(copy=True)
    for v, c in [('temp','temperature'),('rh','humidity'),('pressure','pressure')]:
        if v in df: fields[c] = df[v].to_numpy(copy=True)
    return LR0100(**fields)
