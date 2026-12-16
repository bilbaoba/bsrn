"""Metadata records (LR0001 to LR0009): reading, validation, writing, cross-checks."""
import copy

import pytest

from bsrn.archive import LR0008, LR0009, header


def line(text, width=80):
    return f'{text:<{width}}'


def instrument(number, model, serial, coefficient=8.834):
    return [' -1 -1 -1 Y',
            f'{"Maker & Co":<30} {model:<15} {serial:<18} {"XXX":<8} {number:5d}',
            line('XXX'),
            ' -1  2  -1.000  -1.000  -1.000  -1.000  -1.000  -1.000 -1 -1',
            f'{"Calibration centre":<30} {"A. Person":<40}',
            f'07/30/24 08/06/24  1 {coefficient:12.4f}       0.0580',
            'XXX      XXX      -1      -1.0000      -1.0000',
            'XXX      XXX      -1      -1.0000      -1.0000',
            line('uV/W.m2'), line('XXX')]


def contact(name):
    return [' -1 -1 -1', f'{name:<38} {"+262 262 00 00 00":<20} {"+262 262 00 00 01":<20}',
            f'{"XXX":<15} {"person@example.org":<50}', line('1 Example street')]


HORIZON = (['   0  0  15  0  30  0  45  0  60  0  75  0  90  0 105  0 120  6 135  6 150  8'] +
           [' 165  8 180 11' + '  -1 -1' * 9])

RECORDS = {
    '0001': ['*C0001', ' 82  2 2026  1', '         2         3         4         5        21        22        23        -1'],
    '0002': ['*U0002', *contact('A. Scientist'), *contact('B. Deputy')],
    '0003': ['*U0003', line('XXX'), '@LR4000CONST, 200342, 82004, CERT-1, 10.31, ND, 0.01, 0.999, ND, ND'],
    '0004': ['*U0004', ' -1 -1 -1', ' 11  1', line('1 Example street'), f'{"+262 262 00 00 00":<20} {"XXX":<20}',
             f'{"XXX":<15} {"XXX":<50}', '  69.099 235.484  116 XXXXX', ' -1 -1 -1', *HORIZON],
    '0007': ['*U0007', ' -1 -1 -1', *[line('XXX')] * 5, 'N N N N N N'],
    '0008': ['*U0008', *instrument(82001, 'CMP 22', '200670'), *instrument(82002, 'CMP 22', '200699'),
             *instrument(82003, 'CH1', '190793'), *instrument(82004, 'CGR4', '200342', coefficient=10.31)],
    '0009': ['*U0009', ' -1 -1 -1         2 82001 -1', ' -1 -1 -1         4 82002 -1',
             ' -1 -1 -1         3 82003 -1', ' -1 -1 -1         5 82004 -1'],
}


def metadata_text(version=1):
    """A complete and consistent synthetic header, written by hand from GCOS-174, Table A1."""
    text = '\n'.join('\n'.join(lines) for lines in RECORDS.values()) + '\n'
    return text.replace('2026  1\n', f'2026 {version:2d}\n', 1)


RAW = (metadata_text() + '*C0100\n  1    0 data that must stay as they are \n*U9999\nOther  \n').encode('ascii')


def fields(code, raw=RAW):
    return copy.deepcopy(header.read_header(raw)[code]['fields'])


def errors(code, values, source=None):
    return {e['path']: e['message'] for e in header.validate_record(code, values, source)[1]}


def test_round_trip_is_exact():
    records = header.read_header(RAW)
    assert list(records) == list(RECORDS)
    for code, record in records.items():
        clean, found, notices = header.validate_record(code, record['fields'])
        assert (record['error'], found, notices) == (None, [], [])
        assert clean == record['fields']
        assert header.format_record(code, clean, record['marker']) == '\n'.join(RECORDS[code])
    assert header.rewrite(RAW, {c: r['fields'] for c, r in records.items()}) == RAW
    assert header.cross_checks({c: r['fields'] for c, r in records.items()}, 'RUN', True) == []


def test_values_read():
    assert fields('0001') == dict(stationNumber=82, month=2, year=2026, version=1, quantities=[2, 3, 4, 5, 21, 22, 23])
    station = fields('0004')
    assert (station['latitude'], station['longitude'], station['synop']) == (69.099, 235.484, None)
    assert station['azimuth'].split(',')[-1] == '180' and station['elevation'].split(',')[-1] == '11'
    assert fields('0003')['constants'][0]['k0'] is None
    assert [i['identification'] for i in fields('0008')['instruments']] == [82001, 82002, 82003, 82004]
    assert fields('0009')['assignments'][0]['numOfBand'] is None


def test_rewrite_changes_the_requested_record_only():
    values = fields('0008')
    values['instruments'][1].update(change=True, changeDay=3, changeHour=9, changeMinute=30, serialNumber='210001')
    clean, found, _ = header.validate_record('0008', values)
    out = header.rewrite(RAW, {'0008': clean}, version=2)
    assert not found and fields('0008', out) == clean
    before = {b[0]: RAW[b[1]:b[3]] for b in header.blocks(RAW)}
    after = {b[0]: out[b[1]:b[3]] for b in header.blocks(out)}
    assert [c for c in before if before[c] != after[c]] == ['0001', '0008']
    assert after['0001'] == before['0001'].replace(b'2026  1', b'2026  2')
    # GCOS-174: *C marks a record with a change during the month.
    assert after['0008'].startswith(b'*C0008\n -1 -1 -1 Y\n') and b'\n  3  9 30 Y\n' in after['0008']
    windows = RAW.replace(b'\n', b'\r\n')
    assert header.rewrite(windows, {'0008': clean}, version=2) == out.replace(b'\n', b'\r\n')


def test_optional_record_is_inserted_in_order_and_removed():
    values = dict(header.blank('0006'), manufacturer='Maker', location='Roof', distanceFromSite=0, identification='O3', operating=True)
    clean, found, _ = header.validate_record('0006', values)
    out = header.rewrite(RAW, {'0006': clean})
    assert not found and [b[0] for b in header.blocks(out)][4:6] == ['0006', '0007']
    assert fields('0006', out) == clean
    assert header.rewrite(out, {'0006': None}) == RAW


def test_invalid_values_are_all_reported():
    values = fields('0008')
    values['instruments'][0].update(model='X' * 16, serialNumber='é', manufacturer=None)
    values['instruments'][2].update(change=True, changeDay=3)
    assert set(errors('0008', values)) == {'instruments.0.model', 'instruments.0.serialNumber', 'instruments.0.manufacturer',
                                           'instruments.2.changeHour', 'instruments.2.changeMinute'}
    assert 'instruments' in errors('0008', dict(instruments=[]))
    assert 'elevation' in errors('0004', dict(fields('0004'), elevation='1,2'))
    assert 'quantities' in errors('0001', dict(fields('0001'), quantities=[2, 999]))
    for message in ('é', 'x' * 81, '*C0100'):
        assert 'message' in errors('0003', dict(message=message, constants=[]))
    assert 'constants.0.serialNumber_WRMC' in errors('0003', dict(message=None, constants=[dict(serialNumber_Manufacturer='1')]))
    for code, wrong in (('0100', {}), ('0002', None), ('0009', dict(assignments=3))):
        with pytest.raises(ValueError):
            header.validate_record(code, wrong)


def test_invalid_source_value_does_not_block_other_changes():
    raw = RAW.replace(b'person@example.org', b'person at example ', 1)
    source = fields('0002', raw)
    _, found, notices = header.validate_record('0002', dict(source, deputyName='C. Deputy'), source)
    assert found == [] and [n['path'] for n in notices] == ['scientistMail']
    assert 'scientistMail' in errors('0002', dict(source, scientistMail='another bad one'), source)


def test_unreadable_and_duplicate_records():
    broken = header.read_header(RAW.replace(b'N N N N N N', b'N N N N'))['0007']
    assert broken['fields'] is None and 'Y/N' in broken['error']
    twice = RAW.replace(b'*U0009', b'*U0007\nagain\n*U0009')
    assert 'more than once' in header.read_header(twice)['0007']['error']
    with pytest.raises(ValueError, match='more than once'):
        header.rewrite(twice, {'0007': fields('0007')})


def test_cross_checks_find_each_inconsistency():
    records = {c: fields(c) for c in RECORDS}

    def messages(**changes):
        current = {**copy.deepcopy(records), **{c[1:]: v for c, v in changes.items()}}
        return ' '.join(f"{f['record']} {f['message']}" for f in header.cross_checks(current, 'RUN', True))

    instruments = fields('0008')
    instruments['instruments'][0]['operating'] = False
    instruments['instruments'][3].update(serialNumber='1', meanCalibCoeff1=9.5)
    found = messages(r0008=instruments)
    assert 'not measuring (N): 82001' in found and 'serial number' in found and 'coefficient' in found
    assignments = fields('0009')
    assignments['assignments'][0]['identification'] = 99999
    found = messages(r0009=assignments)
    assert 'not described in LR0008: 99999' in found and 'not assigned to any quantity in LR0009: 82001' in found
    assert 'without an instrument: 5' in messages(r0009=dict(assignments=fields('0009')['assignments'][:3]))
    assert 'assigned twice' in messages(r0009=dict(assignments=fields('0009')['assignments'] * 2))
    assert 'one @LR4000CONST line' in messages(r0003=dict(message=None, constants=[]))
    assert 'station directory' in messages(r0004=dict(fields('0004'), latitude=80.))
    del records['0007']
    assert 'LR0007 is compulsory' in messages()


def test_form_description_covers_every_field():
    specs = header.field_specs()
    for code in RECORDS:
        described = {s['name'] for s in specs[code]}
        entry = fields(code)
        entry = entry[header.LISTS[code]][0] if code in ('0008', '0009') else entry
        assert set(entry) - {'quantities', 'constants'} == described


def test_lr0009_and_wide_quantity_codes():
    record = LR0009(change=True, changeDay=3, changeHour=9, changeMinute=5, radiationQuantityMeasured=131, identification=82001)
    assert record.get_bsrn_format() == '  3  9  5       131 82001 -1'
    # The LR0009 line derived from an LR0008 instrument has the same columns.
    entry = fields('0008')['instruments'][0]
    same = LR0008.model_construct(**entry, radiationQuantityMeasured=131).get_bsrn_format(LR0009Format=True)
    assert same.split('\n')[-1] == ' -1 -1 -1       131 82001 -1'


def test_validators_accept_usual_values():
    assert fields('0004')['latitude'] == 69.099
    for latitude in (69.1, 70, 0.0):
        assert not errors('0004', dict(fields('0004'), latitude=latitude))
    for mail in ('a.b@univ-example.fr', 'a@mail.example.ac.uk', 'a@example.museum'):
        assert not errors('0002', dict(fields('0002'), deputyMail=mail))
    for phone in ('+262 262 00 00 00', '(303) 497-0000', '02.62.00.00.00'):
        assert not errors('0002', dict(fields('0002'), deputyTel=phone))
    assert 'latitude' in errors('0004', dict(fields('0004'), latitude=181))
    assert 'deputyMail' in errors('0002', dict(fields('0002'), deputyMail='a@example'))
