"""Single registry of the automatic QC flags reviewed by Studio.

This module introduces no new nomenclature: flag names, masking targets and
test inputs are those of upstream :mod:`bsrn.qc.wrapper` (``run_qc`` and
``mask_failed_irradiance``). Families, labels and short descriptions are
presentation metadata shared by the review engine, the API, the reports and
the browser, so that a test is described identically everywhere.
"""

VARIABLES = ('ghi', 'bni', 'dhi', 'lwd', 'temp', 'rh', 'pressure', 'swu', 'lwu', 'net')

# Display names. Upstream column ``bni`` is shown as DNI, as in BSRN practice.
VARIABLE_LABELS = {'ghi': 'GHI', 'bni': 'DNI', 'dhi': 'DHI', 'lwd': 'LWD', 'temp': 'Temp',
                   'rh': 'RH', 'pressure': 'Pressure', 'swu': 'SWU', 'lwu': 'LWU', 'net': 'Net'}
VARIABLE_UNITS = {'temp': '°C', 'rh': '%', 'pressure': 'hPa'}

# Ordered families (display order in matrices, flag strips and reports).
FAMILIES = ('PPL', 'ERL', 'Closure', 'Diffuse ratio', 'K-index', 'Tracker')
FAMILY_DESCRIPTIONS = {
    'PPL': 'Physically possible limits (Long & Shi, 2008).',
    'ERL': 'Extremely rare limits (Long & Shi, 2008).',
    'Closure': 'Consistency of GHI with DNI·cos Z + DHI (Long & Shi, 2008).',
    'Diffuse ratio': 'Diffuse fraction k = DHI/GHI limits (Forstinger et al., 2021).',
    'K-index': 'Clearness (kt) and beam transmittance (kb) indices (Forstinger et al., 2021).',
    'Tracker': 'Tracker-off detection from clear-sky GHI and DNI (Forstinger et al., 2021).',
}


def _test(family, label, targets, condition, inputs=None):
    return dict(family=family, label=label, targets=tuple(targets),
                inputs=tuple(inputs or targets), condition=condition)


# Order is significant: it defines ReviewSession.flags and anomaly identifiers.
TESTS = {
    'flagPPLGHI': _test('PPL', 'PPL GHI', ('ghi',), '−4 ≤ GHI ≤ 1.5·E0n·μ0^1.2 + 100'),
    'flagPPLBNI': _test('PPL', 'PPL DNI', ('bni',), '−4 ≤ DNI ≤ E0n'),
    'flagPPLDHI': _test('PPL', 'PPL DHI', ('dhi',), '−4 ≤ DHI ≤ 0.95·E0n·μ0^1.2 + 50'),
    'flagPPLLWD': _test('PPL', 'PPL LWD', ('lwd',), '40 ≤ LWD ≤ 700'),
    'flagERLGHI': _test('ERL', 'ERL GHI', ('ghi',), '−2 ≤ GHI ≤ 1.2·E0n·μ0^1.2 + 50'),
    'flagERLBNI': _test('ERL', 'ERL DNI', ('bni',), '−2 ≤ DNI ≤ 0.95·E0n·μ0^0.2 + 10'),
    'flagERLDHI': _test('ERL', 'ERL DHI', ('dhi',), '−2 ≤ DHI ≤ 0.75·E0n·μ0^1.2 + 30'),
    'flagERLLWD': _test('ERL', 'ERL LWD', ('lwd',), '60 ≤ LWD ≤ 500'),
    'flag3lowSZA': _test('Closure', 'Closure Z ≤ 75°', ('ghi', 'bni', 'dhi'),
                         '|GHI / (DNI·cos Z + DHI) − 1| ≤ 0.08 where Z ≤ 75° and GHI > 50'),
    'flag3highSZA': _test('Closure', 'Closure Z > 75°', ('ghi', 'bni', 'dhi'),
                          '|GHI / (DNI·cos Z + DHI) − 1| ≤ 0.15 where Z > 75° and GHI > 50'),
    'flagKKt': _test('Diffuse ratio', 'k–kt combined', ('ghi', 'dhi'),
                     'k < 0.96 where kt > 0.6, GHI > 150, Z < 85°'),
    'flagKlowSZA': _test('Diffuse ratio', 'k, Z < 75°', ('ghi', 'dhi'), 'k < 1.05 where Z < 75° and GHI > 50'),
    'flagKhighSZA': _test('Diffuse ratio', 'k, Z ≥ 75°', ('ghi', 'dhi'), 'k < 1.10 where Z ≥ 75° and GHI > 50'),
    'flagKbKt': _test('K-index', 'kb < kt', ('ghi', 'bni'), 'kb < kt where GHI > 50'),
    'flagKb': _test('K-index', 'kb limit', ('ghi', 'bni'), 'kb < (1100 + 0.03·elevation) / E0n where GHI > 50'),
    # Upstream kt_limit_test uses GHI only although failures mask GHI and DNI.
    'flagKt': _test('K-index', 'kt limit', ('ghi', 'bni'), 'kt < 1.35 where GHI > 50', inputs=('ghi',)),
    'flagTracker': _test('Tracker', 'Tracker off', ('ghi', 'bni'),
                         'Fails when (GHIc−GHI)/(GHIc+GHI) < 0.2 and (DNIc−DNI)/(DNIc+DNI) > 0.95, Z < 85°'),
}

FLAG_TARGETS = {f: t['targets'] for f, t in TESTS.items()}

# PPL and tracker failures indicate an instrument or tracking fault: high priority.
CRITICAL_FAMILIES = ('PPL', 'Tracker')


def family(flag):
    return TESTS[flag]['family']


def priority(flags):
    """Anomaly priority of a group of failed flags (missing intervals are separate)."""
    return 'critical' if any(TESTS[f]['family'] in CRITICAL_FAMILIES for f in flags) else 'warning'


def registry(flags=None, variables=None):
    """JSON-serializable description of the tests present in a workspace."""
    flags = list(TESTS) if flags is None else list(flags)
    variables = list(VARIABLES) if variables is None else list(variables)
    return dict(
        families=[dict(name=f, description=FAMILY_DESCRIPTIONS[f],
                       tests=[k for k in flags if TESTS[k]['family'] == f]) for f in FAMILIES
                  if any(TESTS[k]['family'] == f for k in flags)],
        tests={k: dict(TESTS[k], targets=list(TESTS[k]['targets']), inputs=list(TESTS[k]['inputs']),
                       critical=TESTS[k]['family'] in CRITICAL_FAMILIES) for k in flags},
        variables={v: dict(label=VARIABLE_LABELS[v], unit=VARIABLE_UNITS.get(v, 'W m⁻²')) for v in variables},
    )
