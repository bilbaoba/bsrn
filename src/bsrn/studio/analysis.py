"""Read-only scientific diagnostics and conservative version migration."""
import hashlib
import json
import numpy as np
import pandas as pd
from bsrn.review.session import Conflict, NoChange, iso, utc, digest, FLAG_TARGETS
from .archives import blocks, unpack


def _json(frame):
    return {c:json.loads(frame[c].to_json(orient='values',double_precision=12)) for c in frame}


def _equal(a, b):
    return (a == b) | (np.isnan(a) & np.isnan(b))


def _runs(pos):
    return [[int(g[0]), int(g[-1])+1] for g in np.split(pos, np.flatnonzero(np.diff(pos)!=1)+1) if len(g)]


def _metadata(library, key, session):
    if not (session.root/'source.json').exists():
        return None
    meta, payload = library.source(key)
    raw = unpack(meta['filename'], payload)
    # Ignore the LR0001 version counter only; every other metadata byte must
    # match. Unknown logical records are deliberately treated as context.
    result=[]
    for code, start, marker, end in blocks(raw):
        if code in ('0100','0300'): continue
        body=raw[marker:end].strip(b'\r\n')
        if code=='0001':
            lines=body.splitlines(); parts=lines[0].split()
            if len(parts)>=4: parts[3]=b'<version>'
            body=b' '.join(parts)+b'\n'+b'\n'.join(lines[1:])
        result.append((code,hashlib.sha256(body).hexdigest()))
    return result


def compare_versions(library, source_id, target_id, source_revision, target_revision):
    if source_id==target_id: raise ValueError('Choose two distinct versions')
    a,b=library.get(source_id),library.get(target_id)
    if (a.manifest['station'],a.manifest['start'],a.manifest['end']) != (b.manifest['station'],b.manifest['start'],b.manifest['end']):
        raise ValueError('Versions must belong to the same station and UTC month')
    ea,eb=a.history(source_revision),b.history(target_revision)
    if digest(a.root/'snapshot.npz')!=a.manifest['snapshot_sha256'] or digest(b.root/'snapshot.npz')!=b.manifest['snapshot_sha256']:
        raise ValueError('Snapshot integrity check failed')
    raw_a,raw_b=a._raw,b._raw
    ma,mb=_metadata(library,source_id,a),_metadata(library,target_id,b)
    metadata_match=ma is not None and mb is not None and ma==mb
    # Legacy and demo projects lack the original metadata: no automatic transfer.
    context_match=metadata_match and all(a.manifest.get(k)==b.manifest.get(k) for k in ('provenance','bsrn_version','qc_mode')) and set(raw_a)==set(raw_b)
    common=list(raw_a.columns.intersection(raw_b.columns))
    same_row=_equal(raw_a[common].to_numpy(),raw_b[common].to_numpy()).all(axis=1) if common else np.zeros(len(raw_a),bool)
    if not context_match: same_row[:]=False
    _,manual_a=a._projection(ea); state_b,manual_b=b._projection(eb)
    plan={}; rows=[]; changed_rows=np.zeros(len(raw_a),bool); changed_means=np.zeros(len(raw_a),bool)
    for v in sorted(set(a.variables)|set(b.variables)):
        av=raw_a[v].to_numpy() if v in a.variables else np.full(len(raw_a),np.nan)
        bv=raw_b[v].to_numpy() if v in b.variables else np.full(len(raw_b),np.nan)
        equal=_equal(av,bv); changed_means|=~equal
        cols=[c for c in (v,v+'_avg',v+'_min',v+'_max',v+'_std') if c in raw_a or c in raw_b]
        exact=np.ones(len(raw_a),bool)
        for c in cols:
            exact &= _equal(raw_a[c].to_numpy(),raw_b[c].to_numpy()) if c in raw_a and c in raw_b else False
        changed_rows|=~exact
        eligible_count=manual_count=0
        if v in a.variables and v in b.variables:
            for action in ('ACCEPT','REJECT','SUSPECT'):
                chosen=manual_a[v].eq(action).to_numpy(); manual_count+=int(chosen.sum())
                eligible=chosen & same_row & np.isfinite(bv) & manual_b[v].eq('').to_numpy()
                if action=='SUSPECT': eligible &= state_b[v].ne('INVALID').to_numpy()
                runs=_runs(np.flatnonzero(eligible)); eligible_count+=int(eligible.sum())
                if runs: plan.setdefault(action,{})[v]=runs
        rows.append(dict(variable=v,unchanged=int(equal.sum()),changed=int((~exact).sum()),recovered=int((~np.isfinite(av)&np.isfinite(bv)).sum()),lost=int((np.isfinite(av)&~np.isfinite(bv)).sum()),source_present=int(np.isfinite(av).sum()),target_present=int(np.isfinite(bv).sum()),manual_cells=manual_count,eligible=eligible_count))
    result=dict(source_id=source_id,target_id=target_id,source_revision=source_revision,target_revision=target_revision,metadata_match=metadata_match,context_match=context_match,components=rows,changed_minutes=int(changed_rows.sum()),changed_mean_minutes=int(changed_means.sum()),eligible=sum(x['eligible'] for x in rows),manual_cells=sum(x['manual_cells'] for x in rows),days=[dict(day=str(d.date()),changed=int(changed_rows[raw_a.index.normalize()==d].sum())) for d in raw_a.index.normalize().unique()])
    result['digest']=hashlib.sha256(json.dumps([result,plan],sort_keys=True).encode()).hexdigest()
    return result,plan


def transfer_versions(library, source_id, target_id, source_revision, target_revision, evidence_digest, operator):
    target=library.get(target_id,write=True)
    source=library.get(source_id)
    if len(source.history())!=source_revision or len(target.history())!=target_revision:
        raise Conflict('A review changed; refresh the comparison')
    result,plan=compare_versions(library,source_id,target_id,source_revision,target_revision)
    if result['digest']!=evidence_digest: raise Conflict('Comparison evidence changed; preview again')
    if not result['eligible']: raise NoChange('No compatible decisions to transfer')
    return target.transfer(plan,operator=operator,expected_revision=target_revision,evidence={**{k:result[k] for k in ('source_id','source_revision','digest')},'source_dataset_id':source.manifest['dataset_id']})


def _median(series):
    arr=series.to_numpy(dtype=float); arr=arr[np.isfinite(arr)]
    return float(np.median(arr)) if len(arr) else None


def instrument_month(session, revision):
    raw=session._raw; eff=session.effective_data(revision,include_review=False)
    z=raw.get('zenith',pd.Series(np.nan,index=raw.index)); day=z<=75; night=z>=96
    rows=[]
    for v in session.variables:
        x=eff[v]; present=raw[v].notna(); valid=x.notna(); daylight=x[day]
        f=[f for f in session.flags if v in FLAG_TARGETS[f]]
        fail=session._qc_flags[f].eq(1).any(axis=1) if f else pd.Series(False,index=raw.index)
        # Count minutes in constant runs >= 10, only daytime, positive values.
        mask=day & x.notna() & x.gt(0); same=x.eq(x.shift()) & mask & mask.shift(fill_value=False)
        groups=(~same).cumsum(); sizes=groups.groupby(groups).transform('size'); constant=mask & (sizes>=10)
        rows.append(dict(variable=v,expected=len(x),source_present=int(present.sum()),retained=int(valid.sum()),failed_minutes=int(fail.sum()),night_offset=_median(x[night]) if v in ('ghi','bni','dhi','swu') else None,night_samples=int(x[night].count()),daytime_p99=float(daylight.quantile(.99)) if daylight.notna().any() else None,constant_minutes=int(constant.sum())))
    residual=pd.Series(np.nan,index=raw.index)
    if {'ghi','bni','dhi'}<=set(eff): residual=(eff.ghi-eff.bni*np.cos(np.deg2rad(z))-eff.dhi).where(day)
    return dict(station=session.manifest['station'],month=session.manifest['start'][:7],revision=revision,components=rows,closure_median=_median(residual),closure_abs_median=_median(residual.abs()),closure_samples=int(residual.count()))


def neighbouring(session, revision, dates, variable, layer):
    if variable not in session.variables or layer not in ('raw','automatic','effective'): raise ValueError('Invalid component or layer')
    if not 1<=len(dates)<=7 or len(set(dates))!=len(dates): raise ValueError('Choose one to seven distinct days')
    frame=session._raw if layer=='raw' else session.effective_data(0 if layer=='automatic' else revision,include_review=False)
    result=[]
    for d in dates:
        t=utc(d+'T00:00:00Z')
        if t not in frame.index: raise ValueError('Day outside selected month')
        x=frame.loc[(frame.index>=t)&(frame.index<t+pd.Timedelta(days=1)),variable]
        result.append(dict(day=d,values=json.loads(x.to_json(orient='values')),present=int(x.count())))
    return dict(variable=variable,layer=layer,revision=revision,days=result)


def solar(session, revision, day, scope, variable, layer):
    if scope not in ('day','month') or layer not in ('raw','automatic','effective') or variable not in session.variables: raise ValueError('Invalid solar explorer parameters')
    frame=session._raw if layer=='raw' else session.effective_data(0 if layer=='automatic' else revision,include_review=False)
    start=utc(day+'T00:00:00Z')
    if start not in frame.index: raise ValueError('Day outside selected month')
    if scope=='day': frame=frame.loc[(frame.index>=start)&(frame.index<start+pd.Timedelta(days=1))]
    geo=session._raw.loc[frame.index]
    if not {'zenith','azimuth'}<=set(geo):
        p=session.manifest.get('provenance',{})
        if not all(p.get(k) is not None for k in ('lat','lon','elev')): return dict(available=False,reason='No stored solar azimuth or station coordinates')
        try:
            from bsrn.physics.geometry import get_solar_position
            geo=get_solar_position(frame.index,lat=p['lat'],lon=p['lon'],elev=p['elev'])
        except (ImportError,ValueError,TypeError) as e: return dict(available=False,reason='Upstream solar geometry unavailable: '+str(e))
    if not (geo.zenith.notna() & geo.azimuth.notna()).any(): return dict(available=False,reason='No usable solar geometry in this interval')
    data=pd.DataFrame({'zenith':geo.zenith,'azimuth':geo.azimuth,'elevation':90-geo.zenith,'value':frame[variable]},index=frame.index)
    if variable+'_clear' in session._raw:
        ref=session._raw.loc[frame.index,variable+'_clear']; data['clear_ratio']=(frame[variable]/ref).where(ref>50)
    flags=session._qc_flags.loc[frame.index,[f for f in session.flags if variable in FLAG_TARGETS[f]]]; data['failed']=flags.eq(1).any(axis=1).astype(float).where(flags.notna().any(axis=1))
    if scope=='month': data=data.loc[data.elevation>0]
    return dict(available=True,scope=scope,variable=variable,layer=layer,revision=revision,time=[iso(t) for t in data.index],**_json(data))
