"""Read-only test diagnostics: the quantities and limits behind each automatic flag.

Nothing here is a QC engine or a source of flags. The equations transcribe the
installed upstream tests (``bsrn.qc.ppl``, ``erl``, ``closure``, ``diff_ratio``,
``k_index``, ``tracker``) so that an operator can see *why* a flag fired; a
parity test (``tests/test_studio_evidence.py``) checks that they reproduce the
upstream flags exactly. Diagnostics are only produced when the workspace was
flagged by the same upstream version as the one installed, using the stored
solar geometry; historical flags always remain authoritative.
"""
import numpy as np

from bsrn.review.flags import TESTS
from bsrn.review.session import package_version


def _elevation(manifest):
    elev = (manifest.get('provenance') or {}).get('elev')
    if elev is not None:
        return float(elev)
    try:
        from bsrn.constants import BSRN_STATIONS
        return float(BSRN_STATIONS[manifest['station']]['elev'])
    except (ImportError, KeyError, TypeError, ValueError):
        return None


def available(manifest):
    return manifest.get('qc_mode') == 'upstream' and manifest.get('bsrn_version') == package_version()


def diagnostics(raw, manifest, flags):
    """Per-flag display series for one day of stored rows (``raw``).

    Returns ``{flag: {references: [...], indices: [...]}}`` where a
    reference is drawn on a component panel (limits, clear-sky inputs, closure
    sum) and an index on a dimensionless panel. Values are ``None`` outside the
    test domain or where inputs are missing.
    """
    if not available(manifest):
        return {}
    n = len(raw)
    with np.errstate(divide='ignore', invalid='ignore'):
        def col(c):
            return raw[c].to_numpy(dtype=float) if c in raw else np.full(n, np.nan)
        z, e0n = col('zenith'), col('bni_extra')
        ghi, bni, dhi, lwd = col('ghi'), col('bni'), col('dhi'), col('lwd')
        mu = np.cos(np.radians(z)); mu_pos = np.maximum(mu, 0)
        kt = ghi / (e0n * mu); kb = bni / e0n
        k = dhi / np.where(ghi > 0, ghi, np.nan)
        out = {}

        def series(values, domain=True):
            v = np.broadcast_to(np.asarray(values, dtype=float), (n,))
            keep = np.broadcast_to(domain, (n,)) & np.isfinite(v)
            return [float(x) if ok else None for x, ok in zip(v, keep)]

        def emit(flag, references=(), indices=()):
            if flag in flags:
                out[flag] = dict(condition=TESTS[flag]['condition'], references=list(references), indices=list(indices))

        def limits(flag, test, variable, lower, upper, values):
            ok = np.isfinite(values)
            emit(flag, references=[dict(variable=variable, label=f'{test} upper limit', kind='limit', values=series(upper, ok)),
                             dict(variable=variable, label=f'{test} lower limit', kind='limit', values=series(lower, ok))])

        limits('flagPPLGHI', 'PPL', 'ghi', -4, 1.5*e0n*mu_pos**1.2+100, ghi)
        limits('flagPPLBNI', 'PPL', 'bni', -4, e0n, bni)
        limits('flagPPLDHI', 'PPL', 'dhi', -4, .95*e0n*mu_pos**1.2+50, dhi)
        limits('flagPPLLWD', 'PPL', 'lwd', 40, 700, lwd)
        limits('flagERLGHI', 'ERL', 'ghi', -2, 1.2*e0n*mu_pos**1.2+50, ghi)
        limits('flagERLBNI', 'ERL', 'bni', -2, .95*e0n*mu_pos**.2+10, bni)
        limits('flagERLDHI', 'ERL', 'dhi', -2, .75*e0n*mu_pos**1.2+30, dhi)
        limits('flagERLLWD', 'ERL', 'lwd', 60, 500, lwd)

        calc = bni*mu + dhi
        ratio = ghi / np.where(calc > 0, calc, np.nan)
        for flag, domain, tol in (('flag3lowSZA', (z <= 75) & (ghi > 50), .08),
                                  ('flag3highSZA', (z > 75) & (ghi > 50), .15)):
            emit(flag, references=[dict(variable='ghi', label='DNI·cos Z + DHI', kind='reference', values=series(calc))],
                 indices=[dict(key='closure', label='GHI / (DNI·cos Z + DHI)', values=series(ratio, domain),
                               limits=[1-tol, 1+tol])])

        for flag, domain, limit in (('flagKKt', (kt > .6) & (ghi > 150) & (z < 85) & (k > 0), .96),
                                    ('flagKlowSZA', (z < 75) & (ghi > 50) & (k > 0), 1.05),
                                    ('flagKhighSZA', (z >= 75) & (ghi > 50) & (k > 0), 1.1)):
            emit(flag, indices=[dict(key='k', label='k = DHI / GHI', values=series(k, domain), limits=[limit])])

        domain = (ghi > 50) & (kb > 0) & (kt > 0)
        emit('flagKbKt', indices=[dict(key='kb', label='kb = DNI / E0n', values=series(kb, domain), limits=[]),
                      dict(key='kt', label='kt = GHI / (E0n·cos Z)', values=series(kt, domain), limits=[])])
        elev = _elevation(manifest)
        if elev is not None:
            emit('flagKb', indices=[dict(key='kb', label='kb = DNI / E0n', values=series(kb, (ghi > 50) & (kb > 0)),
                               limits=[series((1100 + .03*elev) / e0n, (ghi > 50) & (kb > 0))])])
        emit('flagKt', indices=[dict(key='kt', label='kt = GHI / (E0n·cos Z)', values=series(kt, (ghi > 50) & (kt > 0)), limits=[1.35])])

        ghi_c = col('ghi_clear') if 'ghi_clear' in raw else .8*col('ghi_extra')
        bni_c = col('bni_clear') if 'bni_clear' in raw else (ghi_c - .165*ghi_c) / np.maximum(mu, .01)
        t1 = (ghi_c - ghi) / (ghi_c + ghi); t2 = (bni_c - bni) / (bni_c + bni)
        emit('flagTracker', references=[dict(variable='ghi', label='GHIc (tracker reference)', kind='reference', values=series(ghi_c)),
                         dict(variable='bni', label='DNIc (tracker reference)', kind='reference', values=series(bni_c))],
             indices=[dict(key='t1', label='(GHIc − GHI)/(GHIc + GHI)', values=series(t1, z < 85), limits=[.2]),
                      dict(key='t2', label='(DNIc − DNI)/(DNIc + DNI)', values=series(t2, z < 85), limits=[.95])])
    return out
