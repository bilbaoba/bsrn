"""Field-specific BSRN missing values, distinct from automatic QC failures."""
import numpy as np

RADIATION = ('ghi', 'bni', 'dhi', 'lwd', 'swu', 'lwu', 'net')


def missing_codes():
    # The upstream schema is authoritative. The documented LR0100/LR0300
    # values also support standalone review sessions when upstream is absent.
    try:
        from bsrn.archive import LR_SPECS
    except ImportError:
        return {**{v+suffix: (-99.9 if suffix == '_std' else -999)
                   for v in RADIATION for suffix in ('','_avg','_min','_max','_std')},
                'temp': -99.9, 'rh': -99.9, 'pressure': -999}
    codes = {}
    for lr in ('LR0100','LR0300'):
        for field, spec in LR_SPECS[lr].items():
            value = spec.get('missing')
            if isinstance(value, (int,float)):
                c = {'temperature':'temp','humidity':'rh'}.get(field,field)
                codes[c] = value
                if c.endswith('_avg'):
                    codes[c[:-4]] = value
    return codes


def normalize_missing(frame):
    """Normalize measurement fields only, preserving valid negative irradiance."""
    for c, code in missing_codes().items():
        if c in frame:
            frame[c] = frame[c].mask(frame[c].eq(code) | ~np.isfinite(frame[c]))
    return frame


def flag_inputs(flag, targets):
    # QC masking targets and actual test inputs can differ (flagKt uses GHI
    # only, see upstream qc/wrapper.py); the flag registry records both.
    from .flags import TESTS
    return TESTS[flag]['inputs'] if flag in TESTS else targets


def applicable_flags(frame, targets):
    """A failure with missing required measurements is not usable QC evidence.

    Keep original upstream flags in the snapshot; this is a derived view.
    This does not infer applicability from solar-angle or irradiance thresholds.
    """
    out = frame[[f for f in targets if f in frame]].copy()
    for f in out:
        required = flag_inputs(f, targets[f])
        if any(v not in frame for v in required):
            out[f] = np.nan
        else:
            out.loc[~np.isfinite(frame[list(required)]).all(axis=1), f] = np.nan
    return out
