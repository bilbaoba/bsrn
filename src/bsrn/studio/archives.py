"""Strict minute archive ingestion and non-destructive station-to-archive export."""
import calendar
import gzip
import io
import math
import re
from pathlib import Path
import numpy as np
from tempfile import TemporaryDirectory

MAX_BYTES = 64 * 1024 * 1024
NAME = re.compile(r'([a-z]{3})(0[1-9]|1[0-2])(\d{2})\.dat(\.gz)?', re.I)
MARKER = re.compile(rb'(?m)^\*[CU](\d{4})[ \t]*\r?$')


def identity(name):
    m = NAME.fullmatch(name)
    if not m:
        raise ValueError('Expected standard BSRN filename XXXMMYY.dat or XXXMMYY.dat.gz')
    station, month, yy, compressed = m.groups()
    year = int(yy) + (1900 if int(yy) >= 91 else 2000)
    return station.upper(), year, int(month), bool(compressed)


def unpack(name, payload):
    _, _, _, compressed = identity(name)
    if len(payload) > MAX_BYTES:
        raise ValueError('Upload exceeds 64 MiB')
    try:
        if compressed:
            with gzip.GzipFile(fileobj=io.BytesIO(payload)) as f:
                raw = f.read(MAX_BYTES + 1)
        else:
            raw = payload
    except (OSError, EOFError) as exc:
        raise ValueError('Invalid gzip archive') from exc
    if len(raw) > MAX_BYTES:
        raise ValueError('Uncompressed archive exceeds 64 MiB')
    try:
        raw.decode('ascii')
    except UnicodeDecodeError as exc:
        raise ValueError('BSRN archive must contain ASCII text') from exc
    return raw


def blocks(raw):
    matches = list(MARKER.finditer(raw))
    return [(m.group(1).decode(), m.start(), m.end(), matches[i+1].start() if i+1<len(matches) else len(raw)) for i,m in enumerate(matches)]


def validate_structure(name, raw):
    station, year, month, _ = identity(name)
    found = blocks(raw)
    for code in ('0001','0100','0300','4000'):
        if sum(b[0]==code for b in found) > 1:
            raise ValueError(f'Duplicate LR{code} block')
    by = {b[0]:b for b in found}
    if not {'0001','0100'} <= by.keys():
        raise ValueError('LR0001 and LR0100 are required')
    def lines(code):
        _,_,a,b=by[code]
        return raw[a:b].strip(b'\r\n').splitlines()
    try:
        head=lines('0001')[0].split()
        number, hm, hy, ver = map(int,head[:4])
    except (ValueError, IndexError) as exc:
        raise ValueError('Invalid LR0001 header') from exc
    if (hy,hm)!=(year,month):
        raise ValueError('LR0001 date differs from filename')
    n=calendar.monthrange(year,month)[1]*1440
    for code,stride,widths in [('0100',2,(10,11)),('0300',1,(14,)),('4000',1,(12,))]:
        if code not in by: continue
        rows=lines(code)
        if len(rows)!=stride*n:
            raise ValueError(f'LR{code}: expected complete 1-minute grid ({stride*n} lines), got {len(rows)}')
        for i in range(n):
            tokens=[rows[i*stride+j].split() for j in range(stride)]
            if any(len(t)!=w for t,w in zip(tokens,widths)):
                raise ValueError(f'LR{code}: malformed minute {i}')
            try:
                d,m=map(int,tokens[0][:2]); nums=tokens[0][2:]+sum(tokens[1:],[])
                if (d,m)!=(i//1440+1,i%1440) or not all(math.isfinite(float(x)) for x in nums):
                    raise ValueError()
            except ValueError as exc:
                raise ValueError(f'LR{code}: invalid timestamp or numeric value at minute {i}') from exc
    return dict(station=station,year=year,month=month,station_number=number,source_version=ver,records=[x[0] for x in found],minutes=n)


def read_dataset(name, raw):
    from bsrn import BSRNDataset
    from bsrn.archive import STATION_METADATA
    info=validate_structure(name,raw)
    meta=STATION_METADATA.get(info['station'],{})
    expected=meta.get('station_no')
    if expected is not None and expected!=info['station_number']:
        raise ValueError('LR0001 station number differs from station directory')
    # The upstream reader currently requires gzip even for a plain .dat file.
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/(name.lower().removesuffix('.gz')+'.gz')
        path.write_bytes(gzip.compress(raw,mtime=0))
        ds=BSRNDataset.from_file(path,strict=True)
    if ds.resolution!=1 or ds.station_code!=info['station']:
        raise ValueError('Upstream dataset identity or resolution mismatch')
    info['station_number_verified']=expected is not None
    info['station_name']=ds.station_name
    return ds,info


def clean_archive(session, name, payload, revision, *, compressed=True):
    """Use upstream LR models/formatters, replace reviewed records only, preserve other blocks."""
    from bsrn.archive import LR0300
    raw=unpack(name,payload)
    from bsrn.review.adapters import lr0100
    df=session.effective_data(revision,include_review=False)
    states=session.states(revision)
    replacements={}
    # Preserve bytes of unaffected records. Regenerate only a record with rejected data.
    if states[[v for v in ('ghi','bni','dhi','lwd','temp','rh','pressure') if v in states]].eq('INVALID').any().any():
        replacements['0100']=lr0100(session,revision)
    optional=[v for v in ('swu','lwu','net') if v in states]
    if optional and states[optional].eq('INVALID').any().any():
        fields={v+'_'+stat:df[v+'_'+stat].to_numpy(copy=True) for v in optional for stat in ('avg','std','min','max') if v+'_'+stat in df}
        replacements['0300']=LR0300(yearMonth=session.manifest['start'][:7],**fields)
    out=raw
    for code,start,marker_end,end in reversed(blocks(raw)):
        if code not in replacements: continue
        # Replace only invalid fields, using upstream formatter for sentinel/width;
        # preserve the exact original bytes for every unaffected minute and field.
        original=raw[marker_end:end].strip(b'\r\n').splitlines(keepends=True)
        generated=replacements[code].get_bsrn_format(changed=raw[start:start+2]==b'*C').encode('ascii').splitlines()[1:]
        if len(original)!=len(generated): raise ValueError('Formatter output length mismatch')
        stride=2 if code=='0100' else 1
        mappings=[(0,2,'ghi',4),(0,6,'bni',4),(1,0,'dhi',4),(1,4,'lwd',4),(1,8,'temp',1),(1,9,'rh',1),(1,10,'pressure',1)] if code=='0100' else [(0,2,'swu',4),(0,6,'lwu',4),(0,10,'net',4)]
        for row,col,v,width in mappings:
            if v not in states: continue
            for i in np.flatnonzero(states[v].eq('INVALID').to_numpy()):
                k=i*stride+row
                old=original[k]; fresh=generated[k]
                spans=list(re.finditer(rb'\S+',old)); newtokens=fresh.split()
                if len(spans)!=len(newtokens): raise ValueError('Formatter field count mismatch')
                # Preserve spacing, including fixed-width fields, when sentinel has a different length.
                for j in reversed(range(col,col+width)):
                    a,b=spans[j].span(); token=newtokens[j]
                    if len(token)>b-a:
                        extra=len(token)-(b-a)
                        if a>=extra and old[a-extra:a]==b' '*extra and (a==extra or old[a-extra-1:a-extra].isspace()): a-=extra
                        # Nonstandard unpadded source: expand field rather than touch its neighbour.
                    old=old[:a]+token.rjust(b-a)+old[b:]
                original[k]=old
        # The last source row's line ending is restored from the original block.
        tail=raw[marker_end:end]
        newline=b'\r\n' if tail.startswith(b'\r\n') else b'\n'
        body=b''.join(original)
        # Preserve any trailing blank lines, not merely the last newline.
        body+=tail[len(tail.rstrip(b'\r\n')):]
        out=out[:marker_end]+newline+body+out[end:]
    validate_structure(name,out)
    # Re-parse the exported archive, checking all supported LRs before download.
    read_dataset(name,out)
    return gzip.compress(out,mtime=0) if compressed else out
