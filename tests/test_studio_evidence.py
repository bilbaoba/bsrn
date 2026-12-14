import numpy as np
import pandas as pd
import pytest

from bsrn.review.flags import TESTS
from bsrn.review.session import package_version
from bsrn.studio.evidence import diagnostics

LAT, LON, ELEV = -20.90, 55.48, 116.0


def synthetic_day():
    """One UTC day with injected faults that exercise every upstream test."""
    from bsrn.physics.geometry import add_solpos_columns
    idx = pd.date_range('2026-06-15', periods=1440, freq='min', tz='UTC')
    geo = add_solpos_columns(pd.DataFrame(index=idx), lat=LAT, lon=LON, elev=ELEV)
    mu = np.maximum(np.cos(np.radians(geo['zenith'].to_numpy())), 0)
    e0n = geo['bni_extra'].to_numpy()
    rng = np.random.default_rng(7)
    bni = .78*e0n*mu**.25*(mu > 0)*np.clip(1 + rng.normal(0, .05, 1440), 0, None)
    dhi = (60 + 80*rng.random(1440))*mu
    ghi = bni*mu + dhi
    df = pd.DataFrame(dict(ghi=ghi, bni=bni, dhi=dhi, lwd=360 + 20*rng.random(1440)), index=idx)
    noon = int(np.argmax(mu))
    df.iloc[noon-200:noon-190, 0] = 1900          # PPL/ERL GHI, closure, k-index
    df.iloc[noon-150:noon-140, 1] *= .2            # closure
    df.iloc[noon-60:noon-50, 1] = 2                # tracker off (GHI kept)
    df.iloc[noon-100:noon-90, 2] = df['ghi'].iloc[noon-100:noon-90]*1.2  # diffuse ratio
    df.iloc[noon+50:noon+60, 1] = 1500             # PPL/ERL DNI, kb
    df.iloc[noon+100:noon+105, 2] = -10            # PPL DHI
    df.iloc[noon+120:noon+125, 3] = 30             # PPL/ERL LWD
    df.iloc[noon+150:noon+160, 0] *= .5            # closure
    return pd.concat([df, geo], axis=1)


def predicted(diag, frame):
    """Fail mask implied by the displayed quantities and limits (None = not evaluated)."""
    def arr(values):
        return np.array([np.nan if v is None else v for v in values], dtype=float)
    if diag['references'] and diag['references'][0]['kind'] == 'limit':
        upper, lower = (arr(r['values']) for r in diag['references'])
        value = frame[diag['references'][0]['variable']].to_numpy()
        return ~((value >= lower) & (value <= upper)), np.isfinite(upper)
    idx = {i['key']: i for i in diag['indices']}
    if set(idx) == {'kb', 'kt'}:
        kb, kt = arr(idx['kb']['values']), arr(idx['kt']['values'])
        return kb >= kt, np.isfinite(kb)
    if set(idx) == {'t1', 't2'}:
        t1, t2 = arr(idx['t1']['values']), arr(idx['t2']['values'])
        return (t1 < .2) & (t2 > .95), np.isfinite(t1) & np.isfinite(t2)
    (index,) = idx.values()
    values = arr(index['values'])
    limits = [arr(l) if isinstance(l, list) else l for l in index['limits']]
    if len(limits) == 2:
        fail = ~((values >= limits[0]) & (values <= limits[1]))
    else:
        fail = ~(values < limits[0])
    return fail, np.isfinite(values)


def test_diagnostics_reproduce_upstream_flags_exactly():
    from bsrn.qc.wrapper import run_qc
    frame = synthetic_day()
    flagged = run_qc(frame[['ghi', 'bni', 'dhi', 'lwd']].copy(), lat=LAT, lon=LON, elev=ELEV)
    manifest = dict(qc_mode='upstream', bsrn_version=package_version(), station='RUN', provenance=dict(elev=ELEV))
    result = diagnostics(frame, manifest, list(TESTS))
    assert set(result) == set(TESTS)
    for flag, diag in result.items():
        upstream = flagged[flag].to_numpy() == 1
        assert upstream.any() or flag in ('flagKKt', 'flagKhighSZA', 'flag3highSZA'), flag
        fail, evaluated = predicted(diag, frame)
        # Where the quantity is displayed, the displayed limits decide the flag.
        np.testing.assert_array_equal(fail[evaluated], upstream[evaluated], err_msg=flag)
        # Outside the displayed domain the test passes (closure: undefined ratio
        # with GHI > 50 also fails upstream; it is shown on the GHI panel instead).
        outside = ~evaluated & upstream
        if flag.startswith('flag3'):
            calc = frame['bni']*np.cos(np.radians(frame['zenith'])) + frame['dhi']
            assert (calc[outside] <= 0).all(), flag
        else:
            assert not outside.any(), flag


def test_diagnostics_are_read_only_and_version_gated():
    frame = synthetic_day()
    original = frame.copy()
    flags = ['flagPPLGHI', 'flag3lowSZA']
    assert diagnostics(frame, {'qc_mode': 'demo'}, flags) == {}
    assert diagnostics(frame, {'qc_mode': 'upstream', 'bsrn_version': 'other'}, flags) == {}
    result = diagnostics(frame, {'qc_mode': 'upstream', 'bsrn_version': package_version(), 'station': 'RUN'}, flags)
    assert set(result) == set(flags)
    assert result['flagPPLGHI']['condition'] == TESTS['flagPPLGHI']['condition']
    pd.testing.assert_frame_equal(original, frame)


@pytest.mark.parametrize('flag', list(TESTS))
def test_registry_matches_upstream_masking(flag):
    from bsrn.qc import wrapper
    upstream = {f: vs for f, vs in wrapper._QC_SINGLE_FLAG_TARGETS}
    upstream.update({f: vs for fs, vs in wrapper._QC_COMBINED_FLAG_TARGETS for f in fs})
    assert TESTS[flag]['targets'] == upstream[flag]
