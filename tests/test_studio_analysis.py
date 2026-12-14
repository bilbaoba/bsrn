import io, json, zipfile
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from bsrn.review import ReviewSession
from bsrn.review.session import Conflict
from bsrn.studio import archives
from bsrn.studio.library import Library
from bsrn.studio.app import create_app
from bsrn.studio.analysis import compare_versions, transfer_versions, instrument_month, neighbouring, solar
from test_studio_library import archive_bytes


def fixture_import(monkeypatch):
    def read(name,raw):
        info=archives.validate_structure(name,raw); info['station_name']=info['station']
        lines=raw.split(b'*C0100\n',1)[1].split(b'*U9999',1)[0].splitlines()
        first=np.array([[float(x) for x in l.split()[2:6]] for l in lines[::2]])
        return (info,first),info
    def create(ds,path):
        info,first=ds; idx=pd.date_range(f"{info['year']}-{info['month']:02d}-01",periods=info['minutes'],freq='min',tz='UTC')
        df=pd.DataFrame({'ghi':first[:,0],'ghi_avg':first[:,0],'ghi_std':first[:,1],'ghi_min':first[:,2],'ghi_max':first[:,3],'bni':200.,'dhi':20.,'zenith':60.,'azimuth':45.,'flagPPLGHI':0.},index=idx)
        return ReviewSession.create(path,df,info['station'],qc_mode='provided')
    monkeypatch.setattr(archives,'read_dataset',read); monkeypatch.setattr('bsrn.review.adapters.from_dataset',create)


def decision(s,action,points):
    return s.append(action,operator='test',expected_revision=len(s.history()),reason='OTHER',selection={'points':points,'variables':['ghi']})


def test_version_transfer_atomic_and_reversible(tmp_path,monkeypatch):
    fixture_import(monkeypatch); lib=Library(tmp_path/'lib'); raw=archive_bytes()
    a=lib.import_archive('run0226.dat',raw)['id']; s=lib.get(a)
    t0,t1,t2=['2026-02-01T00:0'+str(i)+':00Z' for i in range(3)]
    decision(s,'REJECT',[t0,t1]);decision(s,'ACCEPT',[t2])
    raw2=raw.replace(b'82 2 2026 1',b'82 2 2026 2',1).replace(b'100  1.0',b'101  1.0',1)
    b=lib.import_archive('run0226.dat',raw2)['id']; target=lib.get(b)
    result,plan=compare_versions(lib,a,b,2,0)
    assert result['metadata_match'] and result['context_match'] and result['changed_minutes']==1
    assert result['eligible']==2 and result['manual_cells']==3
    e=transfer_versions(lib,a,b,2,0,result['digest'],'reviewer')
    assert e['action']=='TRANSFER' and e['affected_cells']==2 and e['provenance']['source_id']==a
    assert target.states().ghi.iloc[:3].tolist()==['GOOD','INVALID','GOOD']
    with pytest.raises(Conflict): transfer_versions(lib,a,b,2,0,result['digest'],'reviewer')
    assert compare_versions(lib,a,b,2,1)[0]['eligible']==0
    target.append('UNDO',operator='reviewer',expected_revision=1,target=1)
    assert not target._projection(target.history())[1].ghi.ne('').any()
    target.append('REDO',operator='reviewer',expected_revision=2,target=1)
    assert target.effective_data().ghi.isna().iloc[1]
    assert len(s.history())==2 and target.raw_data().ghi.iloc[1]==100
    c=lib.import_archive('run0226.dat',raw2.replace(b'Original scientific metadata',b'Changed scientific metadata'))['id']
    assert compare_versions(lib,a,c,2,0)[0]['eligible']==0


def test_health_neighbours_solar(tmp_path):
    idx=pd.date_range('2026-02-01',periods=1440,freq='min',tz='UTC')
    df=pd.DataFrame({'ghi':100.,'bni':100.,'dhi':50.,'zenith':60.,'azimuth':90.,'ghi_clear':125.,'flagPPLGHI':0.},index=idx)
    df.loc[idx[0:20],['zenith','ghi']]=[100.,-2.];df.loc[idx[20:40],'ghi']=np.nan
    s=ReviewSession.create(tmp_path/'s',df,'RUN'); h=instrument_month(s,0)
    g=next(c for c in h['components'] if c['variable']=='ghi')
    assert g['night_offset']==-2 and g['night_samples']==20 and g['constant_minutes']>=1300
    assert abs(h['closure_median'])<1e-8 and h['closure_samples']==1400
    r=neighbouring(s,0,['2026-02-01','2026-02-02'],'ghi','effective')
    assert len(r['days'][0]['values'])==1440 and r['days'][0]['present']==1420 and r['days'][1]['present']==0
    with pytest.raises(ValueError): neighbouring(s,0,['2026-03-01'],'ghi','raw')
    r=solar(s,0,'2026-02-01','day','ghi','raw'); assert r['available'] and r['elevation'][0]==-10 and r['value'][20] is None and r['clear_ratio'][40]==.8
    assert all(x>0 for x in solar(s,0,'2026-02-01','month','ghi','effective')['elevation'])
    no=ReviewSession.create(tmp_path/'no',df.drop(columns='azimuth'),'RUN'); assert not solar(no,0,'2026-02-01','day','ghi','raw')['available']


def test_api_permissions_and_batch(tmp_path,monkeypatch):
    fixture_import(monkeypatch); owner=Library(tmp_path/'lib'); raw=archive_bytes(); a=owner.import_archive('run0226.dat',raw)['id']; b=owner.import_archive('run0226.dat',raw.replace(b'82 2 2026 1',b'82 2 2026 2',1))['id']; cab=owner.import_archive('cab0226.dat',archive_bytes(12))['id']
    decision(owner.get(a),'REJECT',['2026-02-01T00:00:00Z'])
    c=TestClient(create_app(library=Library(owner.root,station='RUN',role='operator',operator='authenticated'))); headers={'x-studio-token':c.get('/api/library').json()['token']}
    q=f'?workspace={b}'; r=c.get('/api/versions'+q+f'&source={a}&source_revision=1&revision=0'); assert r.status_code==200
    d=c.get('/api/versions/day'+q+f'&source={a}&source_revision=1&revision=0&day=2026-02-01&variable=ghi'); assert d.status_code==200 and len(d.json()['delta'])==1440
    p=r.json(); body={'source':a,'source_revision':1,'revision':0,'digest':p['digest'],'operator':'spoofed'}
    assert c.post('/api/versions/transfer'+q,json=body,headers=headers).json()['operator']=='authenticated'
    assert c.get('/api/versions'+q+f'&source={cab}&source_revision=0&revision=1').status_code==403
    assert c.get('/api/instrument-health?workspace='+cab).status_code==403
    assert c.get('/api/solar'+q+'&revision=1&day=2026-02-01').status_code==200
    assert c.get('/api/neighbouring'+q+'&revision=1&days=2026-02-01,2026-02-02&variable=ghi').status_code==200
    assert len(c.get('/api/instrument-health'+q).json()['months'])==1
    body={'items':[{'id':a,'revision':1},{'id':b,'revision':1}],'format':'html'}
    r=c.post('/api/batch/reports',json=body,headers=headers); assert r.status_code==200
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert len(z.namelist())==3 and json.loads(z.read('manifest.json'))==body
    body['items'].append({'id':cab,'revision':0}); assert c.post('/api/batch/reports',json=body,headers=headers).status_code==403
    ex=TestClient(create_app(library=Library(owner.root,role='executive'))); eh={'x-studio-token':ex.get('/api/library').json()['token']}
    assert ex.post('/api/versions/transfer'+q,json={'source':a,'source_revision':1,'revision':1,'digest':p['digest'],'operator':'x'},headers=eh).status_code==403
    assert ex.post('/api/batch/reports',json={'items':[{'id':cab,'revision':0}],'format':'html'},headers=eh).status_code==200
