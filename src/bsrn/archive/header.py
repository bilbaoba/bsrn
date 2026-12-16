"""
bsrn.archive.header

Read, validate, cross-check and rewrite the metadata records (LR0001 to LR0009) of a
station-to-archive file. A record is exchanged as a plain dict of JSON values (its
*fields*), named like the ``LR*`` models. Records with several entries hold them in a
list: ``instruments`` (LR0008), ``assignments`` (LR0009), ``constants`` (LR0003).

Rewriting touches the requested records only: every other byte of the file is kept.

References
----------
.. [1] König-Langlo, G., Sieger, R., Schmithüsen, H., Bücker, A., Richter, F. and
   Dutton, E.G. (2013). The Baseline Surface Radiation Network and its World Radiation
   Monitoring Centre at the Alfred Wegener Institute. GCOS-174, Table A1.
"""

import re
import textwrap

from .records_models import (
    LR0001, LR0002, LR0004, LR0005, LR0006, LR0007, LR0008, LR0009,
)
from .specs import (
    LR_SPECS, PYRGEOMETER_BODY, PYRGEOMETER_DOME, QUANTITIES, STATION_METADATA,
    SURFACES, TOPOGRAPHIES,
)

MARKER = re.compile(rb'(?m)^\*[CU](\d{4})[ \t]*\r?$')

#: Metadata records in file order, with their title.
TITLES = {
    "0001": "File identification", "0002": "Contacts", "0003": "Messages",
    "0004": "Station", "0005": "Radiosonde", "0006": "Ozone",
    "0007": "Station history", "0008": "Instruments", "0009": "Assignments",
}
#: Records that a station without the equipment commonly leaves out.
OPTIONAL = ("0005", "0006")
#: Version reserved for unchecked data. GCOS-174 only allows 1 to 99 in submitted files.
RAW_VERSION = 0

_MODELS = {
    "0001": LR0001, "0002": LR0002, "0004": LR0004, "0005": LR0005,
    "0006": LR0006, "0007": LR0007, "0008": LR0008, "0009": LR0009,
}
#: Records made of several entries, with the name of their list.
LISTS = {"0003": "constants", "0008": "instruments", "0009": "assignments"}
_OPTIONS = {
    "quantities_validateFunction": QUANTITIES, "surface_validateFunction": SURFACES,
    "topography_validateFunction": TOPOGRAPHIES, "body_validateFunction": PYRGEOMETER_BODY,
    "dome_validateFunction": PYRGEOMETER_DOME,
}
# LR0007 ends with six Y/N flags that the LR0007 model derives instead of storing.
HISTORY_FLAGS = {
    "measuresSynop": "SYNOP observations",
    "measuresCloudAmount": "Cloud amount",
    "measuresCloudBaseHeight": "Cloud base height",
    "measuresCloudLiquid": "Cloud liquid water",
    "measuresCloudAerosol": "Cloud aerosol distribution",
    "measuresWaterVapour": "Water vapour distribution",
}
#: Terms of an ``@LR4000CONST`` line, in order, with their label.
CONSTANTS = {
    "serialNumber_Manufacturer": "Serial number (manufacturer)",
    "serialNumber_WRMC": "Identification number (WRMC)",
    "certificateCodeID": "Certificate code",
    "C": "C", "k0": "k0", "k1": "k1", "k2": "k2", "k3": "k3", "f": "f",
}
_CALIBRATION = ("startOfCalibPeriod", "endOfCalibPeriod", "numOfComp", "meanCalibCoeff", "stdErrorCalibCoeff")
# Fields of the LR0008 model that are written in LR0009, not in the LR0008 lines.
_FROM_0009 = ("radiationQuantityMeasured", "numOfBand")
_LOCKED = ("stationNumber", "month", "year", "version")


def blocks(raw):
    """
    Locate the logical records of an archive.

    Parameters
    ----------
    raw : bytes
        Uncompressed station-to-archive file.

    Returns
    -------
    blocks : list of tuple
        ``(code, start, marker_end, end)`` per record, in file order.
    """
    found = list(MARKER.finditer(raw))
    return [
        (m.group(1).decode(), m.start(), m.end(),
         found[i + 1].start() if i + 1 < len(found) else len(raw))
        for i, m in enumerate(found)
    ]


# --- Reading -----------------------------------------------------------------


def _columns(line, widths, lead=0):
    """Cut fixed-width fields separated by one blank."""
    out, at = [], lead
    for width in widths:
        out.append(line[at:at + width])
        at += width + 1
    return out


def _tokens(line, widths, lead=1):
    """Blank-separated fields, or fixed columns when a value itself contains blanks."""
    parts = line.split()
    return parts if len(parts) == len(widths) else _columns(line, widths, lead)


def _value(lr, name, token):
    """JSON value of one field; ``None`` when missing, the raw text when unreadable."""
    meta = LR_SPECS[lr][name]
    token = token.strip()
    if not token or token == meta["missing"]:
        return None
    if meta["format"][0] in "IF":
        try:
            number = int(token) if meta["format"][0] == "I" else float(token)
        except ValueError:
            return token
        return None if meta["missing"] is not None and number == meta["missing"] else number
    return token


def _named(lr, names, tokens):
    return {name: _value(lr, name, token) for name, token in zip(names, tokens)}


def _change(lr, line, prefix="change"):
    """Change date of a record line: a day of -1 means no change."""
    names = [prefix + part for part in ("Day", "Hour", "Minute")]
    out = _named(lr, names, line.split()[:3])
    if len(out) != 3:
        raise ValueError("change date expected (day, hour, minute)")
    out[prefix] = out[names[0]] is not None
    return out


def _yes(token):
    if token not in ("Y", "N"):
        raise ValueError(f"Y or N expected, found {token!r}")
    return token == "Y"


def _need(lines, count):
    if len(lines) < count:
        raise ValueError(f"{count} lines expected, found {len(lines)}")


def _read_0001(lines):
    _need(lines, 1)
    out = _named("LR0001", _LOCKED, lines[0].split())
    out["quantities"] = [int(x) for line in lines[1:] for x in line.split() if int(x) != -1]
    return out


def _read_0002(lines):
    _need(lines, 8)
    out = {}
    for who, at in (("scientist", 0), ("deputy", 4)):
        out.update(_change("LR0002", lines[at], who + "Change"))
        names = [who + part for part in ("Name", "Tel", "Fax", "Tcpip", "Mail", "Address")]
        out.update(_named("LR0002", names, _columns(lines[at + 1], (38, 20, 20))
                          + _columns(lines[at + 2], (15, 50)) + [lines[at + 3]]))
    return out


def _read_0003(lines):
    message, constants = [], []
    rest = iter(lines)
    for line in rest:
        if not line.startswith("@LR4000CONST"):
            message.append(line.rstrip())
            continue
        source = [line.rstrip()]
        while source[-1].endswith("&"):
            source.append(next(rest, "").rstrip())
        # A wrapped line ends with "&"; the break stands for a blank.
        terms = [t.strip() for t in " ".join(s.rstrip("&") for s in source).split(",")][1:]
        if len(terms) != len(CONSTANTS):
            message += source
            continue
        constants.append({k: None if t in ("", "ND") else t for k, t in zip(CONSTANTS, terms)})
    text = "\n".join(message).strip("\n")
    return {"message": None if text in ("", "XXX") else text, "constants": constants}


def _read_0004(lines):
    _need(lines, 8)
    out = _change("LR0004", lines[0], "stationDescChange")
    out.update(_named("LR0004", ("surfaceType", "topographyType"), lines[1].split()))
    out.update(_named("LR0004", ("address", "telephone", "fax", "tcpip", "mail"),
                      [lines[2]] + _columns(lines[3], (20, 20)) + _columns(lines[4], (15, 50))))
    out.update(_named("LR0004", ("latitude", "longitude", "altitude", "synop"), _tokens(lines[5], (7, 7, 4, 5))))
    out.update(_change("LR0004", lines[6], "horizonChange"))
    numbers = [int(float(x)) for line in lines[7:] for x in line.split()]
    pairs = [p for p in zip(numbers[::2], numbers[1::2]) if p[0] != -1]
    out["azimuth"] = ",".join(str(a) for a, _ in pairs) or None
    out["elevation"] = ",".join(str(e) for _, e in pairs) or None
    return out


def _read_equipment(lr, names, widths):
    def read(lines):
        _need(lines, 3)
        out = _change(lr, lines[0])
        out["operating"] = _yes(lines[0].split()[-1])
        out.update(_named(lr, names, _columns(lines[1], widths)))
        out["remarks"] = _value(lr, "remarks", lines[2])
        return out
    return read


def _read_0007(lines):
    _need(lines, 7)
    out = _change("LR0007", lines[0])
    names = ("cloudAmount", "cloudBaseHeight", "cloudLiquid", "cloudAerosol", "waterVapour")
    out.update(_named("LR0007", names, lines[1:6]))
    flags = lines[6].split()
    if len(flags) != len(HISTORY_FLAGS):
        raise ValueError("six Y/N flags expected")
    out.update({name: _yes(flag) for name, flag in zip(HISTORY_FLAGS, flags)})
    return out


def _read_0008(lines):
    while len(lines) % 10 and not lines[-1].strip():
        lines = lines[:-1]
    if not lines or len(lines) % 10:
        raise ValueError(f"10 lines per instrument expected, found {len(lines)} lines")
    instruments = []
    for i in range(0, len(lines), 10):
        part = lines[i:i + 10]
        out = _change("LR0008", part[0])
        out["operating"] = _yes(part[0].split()[-1])
        names = ("manufacturer", "model", "serialNumber", "dateOfPurchase", "identification")
        out.update(_named("LR0008", names, _columns(part[1], (30, 15, 18, 8, 5))))
        out["remarks"] = _value("LR0008", "remarks", part[2])
        names = ["pyrgeometerBody", "pyrgeometerDome"]
        names += [f"{n}Band{band}" for band in (1, 2, 3) for n in ("wavelengh", "bandwidth")]
        names += ["maxZenithAngle", "minSpectral"]
        out.update(_named("LR0008", names, _tokens(part[3], (2, 2, 7, 7, 7, 7, 7, 7, 2, 2))))
        out.update(_named("LR0008", ("location", "person"), _columns(part[4], (30, 40))))
        for band in (1, 2, 3):
            out.update(_named("LR0008", [n + str(band) for n in _CALIBRATION],
                              _tokens(part[4 + band], (8, 8, 2, 12, 12), lead=0)))
        out.update(_named("LR0008", ("remarksOnCalib1", "remarksOnCalib2"), part[8:10]))
        instruments.append(out)
    return {"instruments": instruments}


def _read_0009(lines):
    assignments = []
    for line in filter(str.strip, lines):
        parts = line.split()
        if len(parts) != 6:
            raise ValueError(f"six numbers expected: {line.strip()!r}")
        out = _change("LR0009", line)
        out.update(_named("LR0009", ("radiationQuantityMeasured", "identification", "numOfBand"), parts[3:]))
        assignments.append(out)
    return {"assignments": assignments}


_READERS = {
    "0001": _read_0001, "0002": _read_0002, "0003": _read_0003, "0004": _read_0004,
    "0005": _read_equipment("LR0005", (
        "manufacturer", "location", "distanceFromSite", "time1stLaunch", "time2ndLaunch",
        "time3rdLaunch", "time4thLaunch", "identification"), (30, 25, 3, 2, 2, 2, 2, 5)),
    "0006": _read_equipment("LR0006", (
        "manufacturer", "location", "distanceFromSite", "identification"), (30, 25, 3, 5)),
    "0007": _read_0007, "0008": _read_0008, "0009": _read_0009,
}


def blank(code):
    """
    Fields of a record that the file does not have yet.

    Parameters
    ----------
    code : str
        Record number, ``'0001'`` to ``'0009'``.

    Returns
    -------
    fields : dict
        Default values; ``None`` where the station scientist has to fill in.
    """
    if code in ("0008", "0009"):
        return {LISTS[code]: []}
    if code == "0003":
        return {"message": None, "constants": []}
    out = {name: meta["default"] for name, meta in LR_SPECS["LR" + code].items()}
    if code == "0001":
        out["quantities"] = []
    if code == "0007":
        out.update({name: False for name in HISTORY_FLAGS})
    return out


def read_header(raw):
    """
    Read the metadata records of an archive.

    Parameters
    ----------
    raw : bytes
        Uncompressed station-to-archive file (ASCII).

    Returns
    -------
    records : dict
        Record number to ``dict(marker, text, fields, error)``, for the records
        present. An unreadable record has ``fields=None`` and the reason in ``error``.
    """
    records = {}
    for code, start, marker_end, end in blocks(raw):
        if code not in TITLES:
            continue
        text = raw[start:end].decode("ascii", "replace").replace("\r\n", "\n").rstrip("\n")
        record = dict(marker=text[1], text=text, fields=None, error=None)
        if code in records:
            record["error"] = f"LR{code} appears more than once"
        else:
            try:
                record["fields"] = _READERS[code](text.split("\n")[1:])
            except (ValueError, IndexError) as exc:
                record["error"] = f"Unreadable record: {exc}"
        records[code] = record
    return records


# --- Validation --------------------------------------------------------------


def field_specs():
    """
    Describe the editable fields, for the construction of input forms.

    Returns
    -------
    specs : dict
        Record number (or ``'constants'``) to a list of field descriptions: ``name``,
        ``label``, ``type`` (``int``, ``float``, ``bool``, ``str``), ``width``,
        ``required`` and ``options`` (``[code, label]`` pairs) or ``None``.
    """
    specs = {}
    for code in _MODELS:
        specs[code] = []
        for name, meta in LR_SPECS["LR" + code].items():
            if code == "0008" and name in _FROM_0009:
                continue
            kind = {"I": "int", "F": "float"}.get(meta["format"][0], "str")
            if meta["validate_func"] == "L_validateFunction":
                kind = "bool"
            width = re.match(r"[IFA](\d+)", meta["format"])
            table = _OPTIONS.get(meta["validate_func"])
            specs[code].append(dict(
                name=name, label=meta["label"], type=kind, required=meta["mandatory"],
                width=int(width.group(1)) if width else None,
                options=[[v, k.strip()] for k, v in table.items()] if table else None))
    specs["0003"] = [dict(name="message", label=LR_SPECS["LR0003"]["message"]["label"], type="str",
                          required=False, width=None, options=None)]
    specs["0007"] += [dict(name=n, label=label, type="bool", required=True, width=None, options=None)
                      for n, label in HISTORY_FLAGS.items()]
    specs["constants"] = [dict(name=n, label=label, type="str", required=n in _CONST_REQUIRED,
                               width=None, options=None) for n, label in CONSTANTS.items()]
    return specs


_CONST_REQUIRED = ("serialNumber_Manufacturer", "serialNumber_WRMC", "certificateCodeID")


def _reason(exc):
    """Last line of the first Pydantic message, without the field name."""
    errors = exc.errors() if hasattr(exc, "errors") else [{"msg": str(exc)}]
    return errors[0]["msg"].split("\n")[-1].strip()


def _text_problem(value):
    if not value.isascii() or not value.isprintable():
        return "only printable ASCII characters are allowed"
    return None


class _Report:
    """Problems of one record; values already in the source file are not blocking."""

    def __init__(self, source):
        self.errors, self.notices, self.known = [], [], set()
        if source:
            entries = [source] + [e for k in LISTS.values() for e in source.get(k) or []]
            self.known = {(k, v) for e in entries for k, v in e.items() if not isinstance(v, list)}

    def add(self, path, name, value, message):
        known = isinstance(value, (str, int, float)) and (name, value) in self.known
        (self.notices if known else self.errors).append(dict(path=path + name, message=message))


def _clean(code, fields, path, report):
    """Validate one flat set of fields against its model, field by field."""
    model = _MODELS[code]
    record = model.model_construct()
    out = {}
    for name, meta in LR_SPECS["LR" + code].items():
        if code == "0008" and name in _FROM_0009:
            continue
        value = fields.get(name)
        if isinstance(value, str):
            value = value.strip() or None
        if value is None and isinstance(meta["default"], bool):
            value = meta["default"]
        if value is None:
            if meta["mandatory"]:
                report.add(path, name, None, "required")
        else:
            problem = _text_problem(value) if isinstance(value, str) else None
            try:
                if not problem:
                    # One field at a time, so that every problem is reported.
                    model.__pydantic_validator__.validate_assignment(record, name, value)
                    value = getattr(record, name)
            except ValueError as exc:
                problem = _reason(exc)
            if problem:
                report.add(path, name, value, problem)
        out[name] = value
    for name in [n for n in out if n.lower().endswith("change")]:
        parts = [name + part for part in ("Day", "Hour", "Minute")]
        for part in parts:
            if not out[name]:
                out[part] = None
            elif out[part] is None:
                report.add(path, part, None, "required when a change is declared")
    return out


def validate_record(code, fields, source=None):
    """
    Validate the fields of one record.

    Parameters
    ----------
    code : str
        Record number, ``'0001'`` to ``'0009'``.
    fields : dict
        Values to check, as returned by :func:`read_header`.
    source : dict, optional
        Fields of the same record in the original file. An invalid value that is
        already there is reported as a notice, not as an error.

    Returns
    -------
    clean : dict
        Normalized values.
    errors, notices : list of dict
        ``path`` (``'instruments.0.serialNumber'``) and ``message`` per problem.

    Raises
    ------
    ValueError
        If ``code`` is not a metadata record or ``fields`` is not a dict.
    """
    if code not in TITLES or not isinstance(fields, dict):
        raise ValueError("Unknown metadata record")
    report = _Report(source)
    if code in LISTS:
        key = LISTS[code]
        entries = fields.get(key)
        if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
            raise ValueError(f"{key}: list expected")
    if code == "0003":
        out = _clean_0003(fields, report)
    elif code in LISTS:
        out = {key: [_clean(code, e, f"{key}.{i}.", report) for i, e in enumerate(entries)]}
        if not entries:
            report.add("", key, None, "at least one entry is required")
    else:
        out = _clean(code, fields, "", report)
    if code == "0001":
        out["quantities"] = fields.get("quantities") or []
        if not isinstance(out["quantities"], list) or not set(out["quantities"]) <= set(QUANTITIES.values()):
            report.add("", "quantities", None, "unknown quantity (specs.QUANTITIES)")
    if code == "0004" and len((out["azimuth"] or "").split(",")) != len((out["elevation"] or "").split(",")):
        report.add("", "elevation", None, "as many elevations as azimuths are required")
    if code == "0007":
        for name in HISTORY_FLAGS:
            out[name] = bool(fields.get(name))
    return out, report.errors, report.notices


def _clean_0003(fields, report):
    message = fields.get("message") or ""
    if not isinstance(message, str):
        raise ValueError("message: text expected")
    lines = [line.rstrip() for line in message.replace("\r\n", "\n").strip("\n").split("\n")]
    text = "\n".join(lines) or None
    problem = None
    if any(_text_problem(line) for line in lines):
        problem = "only printable ASCII characters are allowed"
    elif any(len(line) > 80 for line in lines):
        problem = "lines are limited to 80 characters"
    elif any(MARKER.match(line.encode("ascii")) for line in lines):
        problem = "a line cannot look like a record marker (*C0000)"
    if problem:
        report.add("", "message", text, problem)
    constants = []
    for i, entry in enumerate(fields["constants"]):
        out = {}
        for name in CONSTANTS:
            value = entry.get(name)
            value = None if value is None else str(value).strip() or None
            if value is None and name in _CONST_REQUIRED:
                report.add(f"constants.{i}.", name, None, "required")
            elif value and ("," in value or "&" in value or _text_problem(value)):
                report.add(f"constants.{i}.", name, value, "commas, & and non-ASCII characters are not allowed")
            out[name] = value
        constants.append(out)
    return {"message": text, "constants": constants}


# --- Writing -----------------------------------------------------------------


def format_record(code, fields, marker=None):
    """
    Write one metadata record in the archive format.

    Parameters
    ----------
    code : str
        Record number, ``'0001'`` to ``'0009'``.
    fields : dict
        Values normalized by :func:`validate_record`.
    marker : {'C', 'U'}, optional
        Marker to keep for LR0001 and LR0003, which carry no change date. The other
        records are marked ``C`` when one of their change dates is set.

    Returns
    -------
    text : str
        Record with its marker line, without a final line break.

    Raises
    ------
    ValueError
        If a required value is missing or a value does not fit its format.
    """
    if code == "0003":
        lines = [f"{line:<80}" for line in (fields["message"] or "XXX").split("\n")]
        for entry in fields["constants"]:
            terms = ["@LR4000CONST"] + [entry[n] or "ND" for n in CONSTANTS]
            lines.append(textwrap.fill(", ".join(terms), width=79).replace("\n", "&\n"))
        return f"*{marker or 'U'}0003\n" + "\n".join(lines)
    model = _MODELS[code]
    if code in LISTS:
        entries = fields[LISTS[code]]
        # The LR0008 model requires the quantity but its ten lines do not contain it.
        extra = {"radiationQuantityMeasured": 2} if code == "0008" else {}
        texts = [model.model_construct(**entry, **extra).get_bsrn_format() for entry in entries]
        changed = any(entry["change"] for entry in entries)
        return "\n".join([f"*{'C' if changed else 'U'}{code}"] + texts)
    record = model.model_construct(**{k: v for k, v in fields.items() if k in model.model_fields})
    if code == "0001":
        return f"*{marker or 'C'}" + record.get_bsrn_format(fields["quantities"])[2:]
    text = record.get_bsrn_format()
    if code == "0007":
        flags = " ".join("Y" if fields[name] else "N" for name in HISTORY_FLAGS)
        text = text[:text.rindex("\n") + 1] + flags
    return text


def rewrite(raw, records, version=None):
    """
    Replace, add or remove metadata records in an archive.

    Parameters
    ----------
    raw : bytes
        Uncompressed station-to-archive file.
    records : dict
        Record number to normalized fields, or ``None`` to remove the record. A
        record equal to the one in the file is left untouched, to the byte.
    version : int, optional
        New data version, written in LR0001.

    Returns
    -------
    raw : bytes
        New file. Records that are not listed keep their original bytes.

    Raises
    ------
    ValueError
        If a record cannot be written, or appears more than once in the file.
    """
    newline = b"\r\n" if b"\r\n" in raw[:200] else b"\n"
    current = read_header(raw)
    for code, fields in sorted(records.items()):
        record = current.get(code)
        if record and record["error"] and "more than once" in record["error"]:
            raise ValueError(record["error"])
        if record and fields is not None and record["fields"] == fields:
            continue
        found = blocks(raw)
        here = next((b for b in found if b[0] == code), None)
        text = b""
        if fields is not None:
            text = format_record(code, fields, record["marker"] if record else None)
            text = text.encode("ascii").replace(b"\n", newline) + newline
        if here:
            raw = raw[:here[1]] + text + raw[here[3]:]
        else:
            at = next((b[1] for b in found if int(b[0]) > int(code)), len(raw))
            raw = raw[:at] + text + raw[at:]
    if version is not None:
        at = next(b[2] for b in blocks(raw) if b[0] == "0001")
        line = re.compile(rb"(\r?\n[ \t]*\d+[ \t]+\d+[ \t]+\d+)[ \t]+\d+").match(raw, at)
        if not line:
            raise ValueError("Invalid LR0001 header")
        raw = raw[:at] + line.group(1) + f" {version:>2d}".encode() + raw[line.end():]
    return raw


# --- Cross-checks ------------------------------------------------------------


def cross_checks(records, station=None, has_lr4000=False):
    """
    Compare the metadata records with each other and with the station directory.

    Parameters
    ----------
    records : dict
        Record number to fields (``None`` when unreadable), for the records present.
    station : str, optional
        Three-letter station code, to compare the coordinates with the directory.
    has_lr4000 : bool, optional
        Whether the file contains LR4000 data.

    Returns
    -------
    findings : list of dict
        ``record`` and ``message`` per inconsistency. They need a human decision:
        none of them makes the file unreadable.
    """
    out = []

    def add(record, message):
        out.append(dict(record=record, message=message))

    for code in TITLES:
        if code not in records and code not in OPTIONAL:
            add(code, f"LR{code} is compulsory in GCOS-174 and absent from the file.")
    instruments = {i["identification"]: i for i in (records.get("0008") or {}).get("instruments", [])}
    assignments = (records.get("0009") or {}).get("assignments", [])
    assigned = {a["identification"] for a in assignments}
    if instruments and assignments:
        unknown = sorted(str(i) for i in assigned - set(instruments))
        if unknown:
            add("0009", f"Instruments assigned but not described in LR0008: {', '.join(unknown)}.")
        unused = sorted(str(i) for i in set(instruments) - assigned)
        if unused:
            add("0008", f"Instruments not assigned to any quantity in LR0009: {', '.join(unused)}.")
        idle = sorted(str(i) for i in assigned & set(instruments) if not instruments[i]["operating"])
        if idle:
            add("0008", f"Assigned in LR0009 but marked as not measuring (N): {', '.join(idle)}.")
    seen = set()
    for a in assignments:
        key = tuple(a[k] for k in ("changeDay", "changeHour", "changeMinute", "radiationQuantityMeasured"))
        if key in seen:
            add("0009", f"Quantity {key[3]} is assigned twice for the same date, which GCOS-174 does not allow.")
        seen.add(key)
    first = records.get("0001")
    if first and assignments:
        # Air temperature, humidity and pressure have no radiation instrument.
        measured = {q for q in first["quantities"] if q < 300 and q not in (21, 22, 23)}
        missing = sorted(measured - {a["radiationQuantityMeasured"] for a in assignments})
        if missing:
            add("0009", f"Quantities listed in LR0001 without an instrument: {', '.join(map(str, missing))}.")
    constants = (records.get("0003") or {}).get("constants", [])
    if has_lr4000 and "0003" in records and not constants:
        add("0003", "LR4000 data need one @LR4000CONST line per pyrgeometer in LR0003.")
    for c in constants:
        wrmc = c["serialNumber_WRMC"] or ""
        instrument = next((i for k, i in instruments.items() if str(k) == wrmc), None)
        if instruments and instrument is None:
            add("0003", f"@LR4000CONST describes instrument {wrmc or '?'} (s/n {c['serialNumber_Manufacturer']}), "
                        "which is not in LR0008.")
        if instrument is None:
            continue
        if str(instrument["serialNumber"]) != c["serialNumber_Manufacturer"]:
            add("0003", f"Instrument {wrmc}: serial number {c['serialNumber_Manufacturer']} in @LR4000CONST, "
                        f"{instrument['serialNumber']} in LR0008.")
        try:
            differs = abs(float(c["C"]) - float(instrument["meanCalibCoeff1"])) > 0.005
        except (TypeError, ValueError):
            differs = False
        if differs:
            add("0003", f"Instrument {wrmc}: coefficient {c['C']} in @LR4000CONST, "
                        f"{instrument['meanCalibCoeff1']:g} in LR0008.")
    site, place = records.get("0004"), STATION_METADATA.get(station or "", {})
    if site and place.get("lat") is not None and place.get("lon") is not None:
        try:
            lat, lon = float(site["latitude"]) - 90, float(site["longitude"]) - 180
        except (TypeError, ValueError):
            return out
        if abs(lat - place["lat"]) > 0.1 or abs(lon - place["lon"]) > 0.1:
            add("0004", f"Coordinates {lat:.3f}, {lon:.3f} differ from the station directory "
                        f"({place['lat']:.3f}, {place['lon']:.3f}).")
    return out
