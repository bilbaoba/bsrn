"""v0.5 regression tests: three data layers, queues, publication, reports."""
import gzip
from pathlib import Path
import json
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from bsrn.review import ReviewSession
from bsrn.studio.app import create_app
from bsrn.studio.demo import demo
from bsrn.studio.quality import monthly_overview, final_check
from bsrn.studio.reports import report_data, html_report, pdf_report


def append(s, action, **kwargs):
    return s.append(action,operator='reviewer',expected_revision=len(s.history()),**kwargs)


def test_layers_and_historical_report(tmp_path):
    s=demo(tmp_path/'demo'); c=TestClient(create_app(s)); st=c.get('/api/state').json()
    q=next(e for e in st['queue'] if e['priority']=='critical' and 'flagPPLGHI' in e['flags'])
    time=q['start']; sel={'start':time,'end':q['end'],'variables':['ghi']}
    baseline=c.get('/api/monthly-overview?revision=0').json(); assert baseline['present']>baseline['auto_retained']
    assert baseline['retained']==baseline['auto_retained'] and baseline['expected']==30*1440*4
    assert baseline['missing_events']>0 and baseline['critical_events']>0
    e=append(s,'ACCEPT',selection=sel,reason='NATURAL_VARIABILITY'); assert e['revision']==1
    after=c.get('/api/monthly-overview?revision=1').json()
    assert after['retained']==baseline['retained']+1 and after['auto_retained']==baseline['auto_retained']
    assert after['manual_accepted']==1
    assert c.get('/api/monthly-overview?revision=0').json()==baseline
    day=c.get('/api/day/'+q['day']).json(); ix=day['time'].index(time)
    assert day['raw']['ghi'][ix]==1700 and day['automatic']['ghi'][ix] is None and day['effective']['ghi'][ix]==1700
    assert day['raw']['flagPPLGHI'][ix]==1
    assert c.get('/api/report?revision=999&format=html').status_code==400
    a=c.get('/api/report?revision=0&format=html'); b=c.get('/api/report?revision=1&format=html'); assert a.status_code==b.status_code==200
    assert b'No manual actions' in a.content and b'NATURAL_VARIABILITY' in b.content
    assert a.headers['x-bsrn-revision']=='0' and b.headers['x-bsrn-revision']=='1'
    assert 'quality-report.html' in b.headers['content-disposition']
    pdf=c.get('/api/report?revision=1&format=pdf'); assert pdf.status_code==200 and pdf.content.startswith(b'%PDF-')
    assert pdf.content==c.get('/api/report?revision=1&format=pdf').content
    assert len(s.history())==1


def test_investigating_and_informational_gaps(tmp_path):
    s=demo(tmp_path/'demo'); q=next(e for e in s.queue() if e['priority']=='missing' and e['day']=='2026-06-12')
    rev=append(s,'INVESTIGATE_EVENT',event_id=q['id'])['revision']
    assert next(e for e in s.queue() if e['id']==q['id'])['status']=='INVESTIGATING'
    # Gaps never prevent validating a day, nor does their disposition reopen it.
    append(s,'VALIDATE_DAY',day=q['day']); append(s,'REVIEW_EVENT',event_id=q['id'])
    assert next(d for d in s.summary() if d['day']==q['day'])['validated']
    append(s,'UNDO',target=rev)
    assert next(d for d in s.summary() if d['day']==q['day'])['validated']
    auto=next(e for e in s.queue() if e['priority']=='critical')
    append(s,'INVESTIGATE_EVENT',event_id=auto['id'])
    with pytest.raises(ValueError,match='outstanding'): append(s,'VALIDATE_DAY',day=auto['day'])


def test_final_gate_acknowledgement(tmp_path,monkeypatch):
    # Standalone complete synthetic month. No upstream dependency; scientific
    # rerun is deliberately not available and must not be shown as passing.
    idx=pd.date_range('2026-02-01','2026-03-01',freq='min',inclusive='left',tz='UTC')
    s=ReviewSession.create(tmp_path/'complete',pd.DataFrame({'ghi':100.,'flagPPLGHI':0.},index=idx),'RUN')
    c=TestClient(create_app(s)); st=c.get('/api/state').json(); h={'x-studio-token':st['token']}
    first=c.get('/api/final-check?revision=0').json(); assert first['blocked'] and not first['ready']
    body=dict(expected_revision=0,comment='Test note',operator='reviewer',check_digest=first['check_digest'])
    assert c.post('/api/final-ack',json=body,headers=h).status_code==400
    for d in st['days']: append(s,'VALIDATE_DAY',day=d['day'])
    rev=len(s.history()); r=c.get(f'/api/final-check?revision={rev}').json(); assert not r['blocked'] and r['warnings']==1 and not r['ready']
    body.update(expected_revision=rev,check_digest=r['check_digest'])
    assert c.post('/api/final-ack',json=body,headers=h).status_code==200
    r2=c.get(f'/api/final-check?revision={rev+1}').json(); assert r2['ready'] and r2['acknowledged'] and not r2['archive_ready']
    assert c.post('/api/final-ack',json={**body,'expected_revision':rev+1},headers=h).status_code==400
    append(s,'ANNOTATE',selection={'start':'2026-02-01T00:00:00Z','end':'2026-02-01T00:01:00Z','variables':['ghi']},comment='new note')
    r3=c.get(f'/api/final-check?revision={rev+2}').json(); assert not r3['acknowledged'] and not r3['ready']
    assert c.get(f'/api/final-check?revision={rev+1}').json()['ready']
    assert c.post('/api/action',json={'action':'ACK_FINAL_CHECK','operator':'x','expected_revision':rev+2},headers=h).status_code==400
    # Escaping in the portable report (untrusted operator comment).
    append(s,'ANNOTATE',selection={'start':'2026-02-01T00:00:00Z','end':'2026-02-01T00:01:00Z','variables':['ghi']},comment='<script>alert(1)</script>')
    report=html_report(report_data(s,s.history())); assert b'&lt;script&gt;' in report and b'<script>alert(1)' not in report


def test_archive_check_structure_gate(tmp_path,monkeypatch):
    from bsrn.studio import archives
    idx=pd.date_range('2026-02-01','2026-03-01',freq='min',inclusive='left',tz='UTC')
    s=ReviewSession.create(tmp_path/'complete',pd.DataFrame({'ghi':100.,'flagPPLGHI':0.},index=idx),'RUN')
    # Isolate gate logic; upstream parser and formatter are integration-test dependencies.
    monkeypatch.setattr(s,'summary',lambda events:[dict(day='2026-02-01',validated=True)])
    monkeypatch.setattr(archives,'read_dataset',lambda *a:(None,{'station_number_verified':True}))
    monkeypatch.setattr(archives,'clean_archive',lambda *a,**k:b'validated archive')
    monkeypatch.setattr('bsrn.studio.quality.post_qc',lambda *a:({},'No retained failures.'))
    monkeypatch.setattr('bsrn.studio.metadata.findings',lambda *a:[])
    source=lambda:({'filename':'run0226.dat'},b'synthetic input')
    check,raw=final_check(s,[],source); assert check['archive_ready'] and raw==b'validated archive'
    def broken(*a,**k): raise ValueError('formatter mismatch')
    monkeypatch.setattr(archives,'clean_archive',broken)
    check,raw=final_check(s,[],source); assert check['blocked'] and not check['archive_ready'] and raw is None
    assert next(x for x in check['checks'] if x['code']=='roundtrip')['status']=='block'
