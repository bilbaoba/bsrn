import pytest
pytest.importorskip('fastapi')
pytest.importorskip('plotly')
from fastapi.testclient import TestClient
from bsrn.studio.demo import demo
from bsrn.studio import create_app


def test_api_roundtrip(tmp_path):
    s=demo(tmp_path/'demo'); c=TestClient(create_app(s)); assert c.get('/').status_code==200
    st=c.get('/api/state').json(); q=st['queue'][0]; assert c.get('/api/day/'+q['day']).json()['revision']==0
    b={'action':'ACCEPT','operator':'tester','reason':'OTHER','expected_revision':0,'selection':{k:q[k] for k in ('start','end','variables')}}
    assert c.post('/api/action',json=b).status_code==403
    headers={'x-studio-token':st['token']}
    assert c.post('/api/action',json=b,headers=headers).status_code==200
    assert c.post('/api/action',json=b,headers=headers).status_code==409
    assert c.get('/api/state').json()['revision']==1
    assert c.get('/api/export.csv?revision=1').status_code==400
    assert c.get('/api/export.csv?revision=1&draft=true').status_code==200
    assert c.get('/api/history.json').json()['events'][0]['action']=='ACCEPT'
    assert c.get('/api/day/2026-07-01').status_code==400
    assert c.get('/api/state',headers={'host':'evil.example'}).status_code==403


def test_duplicate_command_is_rejected_without_new_revision(tmp_path):
    s=demo(tmp_path/'demo'); c=TestClient(create_app(s)); st=c.get('/api/state').json(); q=st['queue'][0]
    h={'x-studio-token':st['token']}
    b={'action':'ACCEPT','operator':'tester','reason':'OTHER','expected_revision':0,'selection':{k:q[k] for k in ('start','end','variables')}}
    assert c.post('/api/action',json=b,headers=h).status_code==200
    b['expected_revision']=1
    response=c.post('/api/action',json=b,headers=h)
    assert response.status_code==422 and response.json()['code']=='NO_CHANGE'
    assert c.get('/api/state').json()['revision']==1
