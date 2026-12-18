import gzip
import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from bsrn.review import ReviewSession
from bsrn.studio.app import create_app
from bsrn.studio.library import Library
from bsrn.studio import archives


def archive_bytes(station_no=82, month=2, year=2026, ghi=100):
    import calendar
    n=calendar.monthrange(year,month)[1]*1440
    rows=[f'*C0001\n {station_no} {month} {year} 1\n         2         3         4         5        21        22        23        -1\n*U0003\nOriginal scientific metadata\n*C0100\n']
    for i in range(n):
        rows.append(f' {i//1440+1:2d} {i%1440:4d}   {ghi:4d}  1.0   98  102    200  2.0  198  202\n           20  1.0   18   22    350  1.0  348  352      20.0  50.0  1000\n')
    rows.append('*U9999\nUnknown record must survive untouched.\n')
    return ''.join(rows).encode('ascii')


def fake_import(monkeypatch):
    """Test catalogue and HTTP independently of the uninstalled upstream package."""
    def read(name,raw):
        info=archives.validate_structure(name,raw); info['station_name']=info['station']; return info,info
    def create(ds,path):
        idx=pd.date_range(f"{ds['year']}-{ds['month']:02d}-01",periods=ds['minutes'],freq='min',tz='UTC')
        frame=pd.DataFrame({'ghi':100.,'bni':200.,'dhi':20.,'lwd':350.,'ghi_avg':100.,'ghi_min':98.,'ghi_max':102.,'ghi_std':1.,'flagPPLGHI':0.},index=idx)
        frame.iloc[0,frame.columns.get_loc('flagPPLGHI')]=1.
        return ReviewSession.create(path,frame,ds['station'],qc_mode='provided')
    monkeypatch.setattr(archives,'read_dataset',read)
    monkeypatch.setattr('bsrn.review.adapters.from_dataset',create)


def test_structure_validation():
    raw=archive_bytes(); info=archives.validate_structure('run0226.dat',raw)
    assert info['minutes']==40320 and info['station_number']==82
    assert archives.unpack('RUN0226.DAT.GZ',gzip.compress(raw))==raw
    for name,payload in [('run0326.dat',raw),('run0226.dat',raw.replace(b'    1    100',b'    0    100',1)),('run0226.dat',raw.replace(b'*C0100',b'*C0200')),('run0226.dat',raw.replace(b'*U9999',b'*C0100'))]:
        with pytest.raises(ValueError): archives.validate_structure(name,payload)
    with pytest.raises(ValueError): archives.unpack('run0226.dat.gz',b'bad gzip')
    with pytest.raises(ValueError): archives.identity('../run0226.dat')


def test_library_upload_versions_and_reopen(tmp_path,monkeypatch):
    fake_import(monkeypatch); lib=Library(tmp_path/'lib',station='RUN',role='operator',operator='station scientist'); c=TestClient(create_app(library=lib))
    st=c.get('/api/library').json(); h={'x-studio-token':st['token']}; raw=archive_bytes()
    r=c.post('/api/import',headers=h,files=[('files',('run0226.dat',raw)),('files',('run0226.dat.gz',gzip.compress(raw))),('files',('cab0226.dat',raw)),('files',('bad.dat',raw))]); assert r.status_code==200
    results=r.json()['results']; assert [x['status'] for x in results]==['imported','existing','rejected','rejected']; key=results[0]['id']; q='?workspace='+key
    assert results[1]['id']==key
    s=c.get('/api/state'+q).json(); ev=s['queue'][0]
    body=dict(action='ACCEPT',operator='spoofed',reason='OTHER',expected_revision=0,selection={k:ev[k] for k in ('start','end','variables')})
    assert c.post('/api/action'+q,headers=h,json=body).status_code==200
    assert c.get('/api/history.json'+q).json()['events'][0]['operator']=='station scientist'
    assert c.get('/api/archive'+q+'&revision=1&format=original').content==raw
    assert c.get('/api/archive'+q+'&revision=1&format=dat').status_code==400
    # Same station/month with changed source is a separate immutable review.
    raw2=archive_bytes(ghi=101); new=lib.import_archive('run0226.dat',raw2)['id']; assert key!=new
    reopened=Library(lib.root); assert reopened.get(key).history()[0]['action']=='ACCEPT'; assert len(reopened.catalogue())==2
    assert reopened.get(new).history()==[]
    assert not list(lib.root.glob('.import-*'))


def test_station_scopes_and_authenticated_executive(tmp_path,monkeypatch):
    fake_import(monkeypatch); lib=Library(tmp_path/'lib'); key=lib.import_archive('run0226.dat',archive_bytes())['id']; cab=lib.import_archive('cab0226.dat',archive_bytes(12))['id']
    from bsrn.studio.auth import Profiles,password_hash
    config=tmp_path/'users.json'; pw='a-long-test-password'; config.write_text(json.dumps({'run-user':{'role':'operator','station':'RUN','password_hash':password_hash(pw)},'committee':{'role':'executive','password_hash':password_hash(pw)}}))
    c=TestClient(create_app(library=lib,profiles=Profiles(lib,config)))
    assert c.get('/api/library').status_code==401
    assert c.get('/api/library',auth=('run-user','wrong')).status_code==401
    run=('run-user',pw); committee=('committee',pw)
    st=c.get('/api/library',auth=run).json(); assert [x['station'] for x in st['workspaces']]==['RUN']
    assert c.get('/api/state?workspace='+cab,auth=run).status_code==403
    assert c.get('/api/history.json?workspace='+cab,auth=run).status_code==403
    for path in ['/api/monthly-overview','/api/final-check','/api/report']:
        assert c.get(path+'?workspace='+cab+'&revision=0',auth=run).status_code==403
    assert c.get('/api/monthly-overview?workspace='+cab+'&revision=0',auth=committee).status_code==200
    assert c.get('/api/report?workspace='+cab+'&revision=0',auth=committee).status_code==200
    assert c.post('/api/final-ack?workspace='+key,auth=committee,headers={'x-studio-token':st['token']},json={}).status_code==403
    assert c.get('/api/archive?workspace='+cab+'&revision=0&format=original',auth=run).status_code==403
    assert len(c.get('/api/library',auth=committee).json()['workspaces'])==2
    assert c.get('/api/state?workspace='+key,auth=committee).json()['writable'] is False
    assert c.post('/api/action?workspace='+key,auth=committee,headers={'x-studio-token':st['token']},json={}).status_code==403
    assert c.post('/api/import',auth=committee,headers={'x-studio-token':st['token']},files={'files':('run0226.dat',archive_bytes())}).status_code==403


def test_upstream_roundtrip_if_installed(tmp_path):
    pytest.importorskip('bsrn.dataset')
    lib=Library(tmp_path/'lib'); raw=archive_bytes(); key=lib.import_archive('run0226.dat',raw)['id']; s=lib.get(key)
    # Reject one variable explicitly, then export via upstream writer and re-parse.
    time='2026-02-01T10:00:00Z'; end='2026-02-01T10:01:00Z'
    s.append('REJECT',operator='tester',expected_revision=0,reason='OTHER',selection={'start':time,'end':end,'variables':['bni']})
    out=archives.clean_archive(s,'run0226.dat',raw,1,compressed=False)
    ds,info=archives.read_dataset('run0226.dat',out)
    from bsrn.archive import LR_SPECS
    assert ds.lr0100.bni_avg[600]==LR_SPECS['LR0100']['bni_avg']['missing']
    assert ds.lr0100.bni_std[600]==LR_SPECS['LR0100']['bni_std']['missing']
    assert out.endswith(b'*U9999\nUnknown record must survive untouched.\n')
    assert b'Original scientific metadata' in out


def test_export_splice_preserves_original_and_undo(tmp_path,monkeypatch):
    """Exercise archive assembly with a small stand-in for the upstream writer."""
    import sys,types
    fake_import(monkeypatch); lib=Library(tmp_path/'lib'); raw=archive_bytes(); key=lib.import_archive('run0226.dat',raw)['id']; s=lib.get(key)
    # The first GHI is auto rejected in this fixture. Fake the formatter's
    # representation of the missing codes while retaining original other fields.
    class Record:
        def __init__(self,df): self.df=df
        def get_bsrn_format(self,changed=True):
            lines=raw.split(b'*C0100\n',1)[1].split(b'*U9999',1)[0].splitlines()
            for i in np.flatnonzero(self.df.ghi.isna().to_numpy()):
                t=lines[i*2].split(); t[2:6]=[b'-999',b'-99.9',b'-999',b'-999']; lines[i*2]=b' '.join(t)
            return (b'*C0100\n'+b'\n'.join(lines)).decode('ascii')
    mod=types.ModuleType('bsrn.archive'); mod.LR0300=object; monkeypatch.setitem(sys.modules,'bsrn.archive',mod)
    monkeypatch.setattr('bsrn.review.adapters.lr0100',lambda session,rev:Record(session.effective_data(rev)))
    result=archives.clean_archive(s,'run0226.dat',raw,0,compressed=False)
    old=raw.split(b'*C0100\n')[1].splitlines(); new=result.split(b'*C0100\n')[1].splitlines(); assert new[0].split()[2:6]==[b'-999',b'-99.9',b'-999',b'-999']; assert new[0].split()[6:]==old[0].split()[6:]; assert new[1:]==old[1:]
    assert result.split(b'*C0100\n')[0]==raw.split(b'*C0100\n')[0]
    assert gzip.decompress(archives.clean_archive(s,'run0226.dat',raw,0,compressed=True))==result
    selection={'start':'2026-02-01T00:00:00Z','end':'2026-02-01T00:01:00Z','variables':['ghi']}
    s.append('ACCEPT',operator='tester',expected_revision=0,reason='OTHER',selection=selection)
    assert archives.clean_archive(s,'run0226.dat',raw,1,compressed=False)==raw
    s.append('UNDO',operator='tester',expected_revision=1,target=1)
    assert archives.clean_archive(s,'run0226.dat',raw,2,compressed=False)==result


def test_hash_integrity_and_version_metadata(tmp_path,monkeypatch):
    import hashlib
    fake_import(monkeypatch); lib=Library(tmp_path/'lib'); raw=archive_bytes()
    a=lib.import_archive('run0226.dat',raw)
    assert a['content_sha256']==hashlib.sha256(raw).hexdigest() and not a['distinct_version']
    key=a['id']; s=lib.get(key)
    s.append('ACCEPT',operator='operator',expected_revision=0,reason='OTHER',selection={'start':'2026-02-01T00:00:00Z','end':'2026-02-01T00:01:00Z','variables':['ghi']})
    b=lib.import_archive('run0226.dat.gz',gzip.compress(raw,mtime=5))
    assert b['status']=='existing' and b['id']==key and len(lib.get(key).history())==1
    c=lib.import_archive('run0226.dat',archive_bytes(ghi=111))
    assert c['distinct_version'] and c['id']!=key and c['content_sha256']!=a['content_sha256']
    assert {w['content_sha256'] for w in lib.catalogue()}=={a['content_sha256'],c['content_sha256']}
    (s.root/'source.bin').write_bytes(raw+b'corrupted')
    with pytest.raises(ValueError,match='integrity'): lib.import_archive('run0226.dat',raw)
    assert len(s.history())==1


def test_remove_workspace_recovery_and_permissions(tmp_path, monkeypatch):
    fake_import(monkeypatch)
    lib=Library(tmp_path/'lib'); key=lib.import_archive('run0226.dat',archive_bytes())['id']
    other=lib.import_archive('run0226.dat',archive_bytes(ghi=111))['id']
    s=lib.get(key); s.append('ACCEPT',operator='operator',expected_revision=0,reason='OTHER',selection={'start':'2026-02-01T00:00:00Z','end':'2026-02-01T00:01:00Z','variables':['ghi']})
    c=TestClient(create_app(library=lib)); h={'x-studio-token':c.get('/api/library').json()['token']}
    url='/api/library/'+key+'?dataset_id='+s.manifest['dataset_id']+'&revision='
    assert c.delete(url+'1').status_code==403
    assert c.delete(url+'0',headers=h).status_code==409
    assert c.delete(url+'1',headers=h).status_code==200
    assert not (lib.root/key).exists()
    assert [w['id'] for w in lib.catalogue()]==[other]
    recovery=list((lib.root/'.trash').iterdir()); assert len(recovery)==1
    assert ReviewSession.open(recovery[0]).history()[0]['action']=='ACCEPT'
    assert (recovery[0]/'source.bin').read_bytes()==archive_bytes()
    again=lib.import_archive('run0226.dat',archive_bytes())['id']; assert again==key
    assert lib.get(key).history()==[]
    assert c.delete(url+'1',headers=h).status_code==409
    for role, station in [('executive',None),('operator','CAB')]:
        viewer=TestClient(create_app(library=Library(lib.root,role=role,station=station)))
        token=viewer.get('/api/library').json()['token']
        assert viewer.delete(url+'1',headers={'x-studio-token':token}).status_code==403


def test_remove_a_whole_station(tmp_path, monkeypatch):
    fake_import(monkeypatch)
    lib=Library(tmp_path/'lib'); cab=lib.import_archive('cab0226.dat',archive_bytes(12))['id']
    keys=[lib.import_archive(f'run{m:02d}{y%100}.dat',archive_bytes(month=m,year=y))['id'] for m,y in [(12,2025),(1,2026)]]
    c=TestClient(create_app(library=lib)); h={'x-studio-token':c.get('/api/library').json()['token']}
    url='/api/library/delete-station'; shown={k:0 for k in keys}; body=dict(station='RUN',workspaces=shown)
    def active(): return {w['id'] for w in lib.catalogue()}
    assert c.post(url,json=body).status_code==403
    # The operator must have seen every file, at its current revision.
    for seen in ({keys[0]:0},{**shown,cab:0},{**shown,keys[0]:1}):
        assert c.post(url,headers=h,json=dict(body,workspaces=seen)).status_code==409
    for wrong in ({'station':'RUN'},dict(body,station='../'),dict(body,station='PAY')):
        assert c.post(url,headers=h,json=wrong).status_code==400
    for role, station in [('executive',None),('operator','CAB')]:
        viewer=TestClient(create_app(library=Library(lib.root,role=role,station=station)))
        token=viewer.get('/api/library').json()['token']
        assert viewer.post(url,headers={'x-studio-token':token},json=body).status_code==403
    assert active()=={cab,*keys} and not (lib.root/'.trash').exists()
    r=c.post(url,headers=h,json=body); assert r.status_code==200 and r.json()['deleted']==2
    assert active()=={cab}
    tombs=list((lib.root/'.trash').iterdir())
    assert {t.name[:64] for t in tombs}==set(keys) and {t.name for t in tombs}==set(r.json()['recovery'])
    tombs[0].rename(lib.root/tombs[0].name[:64])  # documented recovery
    assert lib.get(tombs[0].name[:64]).manifest['station']=='RUN'


def test_remove_station_interrupted(tmp_path, monkeypatch):
    """A folder in use stops the removal; the files not removed stay usable."""
    fake_import(monkeypatch)
    lib=Library(tmp_path/'lib'); [lib.import_archive(f'run0{m}26.dat',archive_bytes(month=m)) for m in (1,2)]
    from bsrn.studio import library as module
    move=module.move_folder; calls=[]
    def locked(source,target):
        calls.append(source)
        if len(calls)==2: raise PermissionError('in use')
        move(source,target)
    monkeypatch.setattr(module,'move_folder',locked)
    with pytest.raises(ValueError,match='1 of 2 files removed'): lib.delete_station('RUN',expected={w['id']:0 for w in lib.catalogue()})
    left=lib.catalogue(); assert len(left)==1 and lib.get(left[0]['id']).history()==[]
    assert lib.delete_station('RUN',expected={left[0]['id']:0})['deleted']==1 and lib.catalogue()==[]
