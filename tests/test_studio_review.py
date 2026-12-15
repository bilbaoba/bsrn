import json
import sqlite3
from contextlib import closing
import numpy as np
import pandas as pd
import pytest
from bsrn.review import ReviewSession, Conflict, FLAG_TARGETS

@pytest.fixture
def session(tmp_path):
    idx=pd.date_range('2026-02-01',periods=8,freq='min',tz='UTC')
    df=pd.DataFrame({'ghi':[100.,200,300,400,500,600,700,np.nan], 'bni':100., 'dhi':20.,
                     'ghi_avg':[100.,200,300,400,500,600,700,np.nan], 'ghi_std':2.,'ghi_min':1.,'ghi_max':9.,
                     'flagPPLGHI':[0,1,1,0,0,0,0,0],'flagTracker':[0,0,0,1,0,0,0,0]},index=idx)
    return ReviewSession.create(tmp_path/'review',df,'RUN')

def sel(a=0,b=2,variables=None):
    return {'start':f'2026-02-01T00:{a:02d}:00Z','end':f'2026-02-01T00:{b:02d}:00Z','variables':variables or ['ghi']}

def apply(s,action,**kw):
    return s.append(action,operator='tester',expected_revision=len(s.history()),reason='OTHER',**kw)

def test_automatic_and_statistics(session):
    raw=session.raw_data(); out=session.effective_data(); assert raw.iloc[1].ghi==200
    assert out.iloc[1][['ghi','ghi_avg','ghi_min','ghi_max','ghi_std']].isna().all()
    assert np.isnan(out.iloc[3].bni) and out.iloc[3].dhi==20
    assert out.iloc[1].flagPPLGHI==1
    assert session.states().iloc[0].dhi=='NOT_TESTED'

def test_overlap_targeted_undo_and_redo(session):
    a=apply(session,'REJECT',selection=sel(0,4)); b=apply(session,'ACCEPT',selection=sel(1,3))
    assert session.states().ghi.iloc[:4].tolist()==['INVALID','GOOD','GOOD','INVALID']
    apply(session,'UNDO',target=a['revision']); assert session.states().ghi.iloc[:4].tolist()==['GOOD','GOOD','GOOD','INVALID']
    apply(session,'UNDO',target=b['revision']); assert session.states().ghi.iloc[1]=='INVALID'
    apply(session,'REDO',target=a['revision']); assert session.states().ghi.iloc[0]=='INVALID'
    apply(session,'REDO',target=b['revision']); assert session.states().ghi.iloc[1]=='GOOD'
    assert session.states(0).ghi.iloc[0]=='GOOD'
    assert ReviewSession.open(session.root).states().equals(session.states())

def test_exact_points_and_reset(session):
    points=['2026-02-01T00:01:00Z','2026-02-01T00:05:00Z']
    apply(session,'ACCEPT',selection={'points':points,'variables':['ghi']})
    assert session.states().ghi.iloc[1]=='GOOD' and session.states().ghi.iloc[2]=='INVALID'
    apply(session,'RESET',selection=sel(1,2)); assert session.states().ghi.iloc[1]=='INVALID'
    assert session.states().ghi.iloc[5]=='GOOD'

def test_missing_not_restorable_and_suspect(session):
    with pytest.raises(ValueError): apply(session,'ACCEPT',selection=sel(7,8))
    apply(session,'ACCEPT',selection=sel(6,8)); assert session.states().ghi.iloc[7]=='MISSING'
    apply(session,'SUSPECT',selection=sel(0,3)); assert session.states().ghi.iloc[:3].tolist()==['SUSPECT','INVALID','INVALID']

def test_conflict_and_immutable_journal(session):
    apply(session,'REJECT',selection=sel())
    with pytest.raises(Conflict): session.append('RESET',operator='x',expected_revision=0,selection=sel())
    with closing(sqlite3.connect(session.root/'review.sqlite')) as db:
        with pytest.raises(sqlite3.IntegrityError): db.execute('DELETE FROM events')
    assert len(session.history())==1

def test_day_workflow(session):
    day='2026-02-01'; q=session.queue()[0]; assert q['minutes']==3
    with pytest.raises(ValueError): apply(session,'VALIDATE_DAY',day=day)
    apply(session,'DEFER',event_id=q['id']); assert session.queue()[0]['status']=='DEFERRED'
    apply(session,'REVIEW_EVENT',event_id=q['id']); v=apply(session,'VALIDATE_DAY',day=day)
    assert session.summary()[0]['validated']
    apply(session,'UNDO',target=v['revision']); assert not session.summary()[0]['validated']
    apply(session,'REDO',target=v['revision']); assert session.summary()[0]['validated']
    apply(session,'REJECT',selection=sel(4,5)); assert not session.summary()[0]['validated']

def test_bad_selection_and_source_copy(session):
    with pytest.raises(ValueError): apply(session,'REJECT',selection={'start':'2026-02-01T00:00:00','end':'2026-02-01T00:01:00Z','variables':['ghi']})
    with pytest.raises(ValueError): apply(session,'REJECT',selection=sel(1,1))
    with pytest.raises(ValueError): apply(session,'REJECT',selection=sel(1,2,['unknown']))
    raw=session.raw_data(); raw.iloc[0,0]=-1; assert session.raw_data().iloc[0,0]==100
    with pytest.raises(ValueError): session.history(99)

def test_snapshot_integrity(session):
    p=session.root/'snapshot.npz'; p.write_bytes(p.read_bytes()+b'x')
    with pytest.raises(ValueError): ReviewSession.open(session.root)

def test_upstream_mapping_if_installed(session):
    wrapper=pytest.importorskip('bsrn.qc.wrapper')
    raw=session.raw_data(); expected=wrapper.mask_failed_irradiance(raw.copy(),flag_remove=False)
    actual=session.effective_data()
    for v in ['ghi','bni','dhi']: pd.testing.assert_series_equal(expected[v],actual[v])
    upstream={f:vs for f,vs in wrapper._QC_SINGLE_FLAG_TARGETS}
    upstream.update({f:vs for fs,vs in wrapper._QC_COMBINED_FLAG_TARGETS for f in fs})
    assert upstream==FLAG_TARGETS

def test_upstream_dataset_adapter_if_installed(tmp_path):
    pytest.importorskip('bsrn.dataset')
    from bsrn import BSRNDataset
    from bsrn.archive import LR0100
    from bsrn.review.adapters import from_dataset
    n=28*1440
    ds=BSRNDataset(station_code='RUN',year=2026,month=2,resolution=1,
                   lr0100=LR0100(yearMonth='2026-02',ghi_avg=np.full(n,100.),
                                 ghi_std=np.full(n,1.),ghi_min=np.full(n,98.),ghi_max=np.full(n,102.),
                                 bni_avg=np.full(n,100.),dhi_avg=np.full(n,20.),lwd_avg=np.full(n,350.)))
    ds.data().loc[:,'ghi']=np.nan # simulate an upstream masked cache
    s=from_dataset(ds,tmp_path/'upstream',tests=('ppl',))
    assert s.raw_data().ghi.iloc[0]==100
    assert s.raw_data().ghi_std.iloc[0]==1
    assert ds.data().ghi.isna().all()
    r=s.to_lr0100(); assert len(r.ghi_avg)==n


def test_duplicate_decisions_do_not_create_revisions(session):
    first=apply(session,'ACCEPT',selection=sel(1,3))
    assert first['affected_cells']==2
    for _ in range(3):
        with pytest.raises(ValueError,match='No change'):
            apply(session,'ACCEPT',selection=sel(1,3))
    assert len(session.history())==1
    second=apply(session,'ACCEPT',selection=sel(2,5))
    assert second['affected_cells']==2
    assert second['changes']=={'ghi':[[3,5]]}
    # Undoing the first action removes its effect even when the second request overlapped.
    apply(session,'UNDO',target=first['revision'])
    assert session.states().ghi.iloc[1:5].tolist()==['INVALID','INVALID','GOOD','GOOD']
    apply(session,'ACCEPT',selection=sel(1,3))
    assert session.states().ghi.iloc[1:3].tolist()==['GOOD','GOOD']
    assert ReviewSession.open(session.root).states().equals(session.states())


def test_duplicate_reset_reject_and_events(session):
    a=apply(session,'REJECT',selection=sel(1,3))
    assert a['affected_cells']==2 # confirms automatic rejection, first manual decision
    with pytest.raises(ValueError,match='No change'): apply(session,'REJECT',selection=sel(1,3))
    apply(session,'RESET',selection=sel(1,3))
    with pytest.raises(ValueError,match='No change'): apply(session,'RESET',selection=sel(1,3))
    with pytest.raises(ValueError,match='No change'): apply(session,'SUSPECT',selection=sel(1,3))
    event=session.queue()[0]['id']; day='2026-02-01'
    apply(session,'REVIEW_EVENT',event_id=event)
    with pytest.raises(ValueError,match='already'): apply(session,'REVIEW_EVENT',event_id=event)
    apply(session,'VALIDATE_DAY',day=day)
    with pytest.raises(ValueError,match='already'): apply(session,'VALIDATE_DAY',day=day)
    apply(session,'REOPEN_EVENT',event_id=event)
    assert session.queue()[0]['status']=='PENDING' and not session.summary()[0]['validated']


def test_per_variable_change_and_missing_cells(session):
    apply(session,'ACCEPT',selection=sel(6,7,['ghi']))
    e=apply(session,'ACCEPT',selection=sel(6,8,['ghi','bni']))
    assert e['changes']=={'bni':[[6,8]]}
    assert e['affected_cells']==2
    assert session.states().ghi.iloc[7]=='MISSING'
    apply(session,'UNDO',target=e['revision'])
    assert session.states().bni.iloc[6]=='GOOD'
    assert session.effective_data().review_manual_bni.iloc[6]==''


def test_source_missing_codes_and_applicability(tmp_path):
    idx=pd.date_range('2026-02-01',periods=5,freq='min',tz='UTC')
    frame=pd.DataFrame({'ghi':[-999.,-2.,100.,100.,100.], 'bni':[200.,200.,-999.,200.,200.], 'dhi':20.,
        'ghi_avg':[-999.,-2.,100.,100.,100.], 'ghi_std':[-99.9,1.,-99.9,1.,1.], 'temp':[-99.9,-2.,20.,20.,20.],
        'flagPPLGHI':[1.,0.,0.,1.,0.], 'flag3lowSZA':[1.,0.,1.,0.,0.], 'flagKt':[1.,0.,1.,0.,0.]},index=idx)
    s=ReviewSession.create(tmp_path/'gaps',frame,'RUN'); raw=s.raw_data(); qc=s.flag_data(); states=s.states()
    assert np.isnan(raw.ghi.iloc[0]) and np.isnan(raw.ghi_std.iloc[0]) and np.isnan(raw.temp.iloc[0])
    assert raw.ghi.iloc[1]==-2 and raw.temp.iloc[1]==-2
    assert raw.flagPPLGHI.iloc[0]==1 and np.isnan(qc.flagPPLGHI.iloc[0])
    assert np.isnan(qc.flag3lowSZA.iloc[0]) and np.isnan(qc.flag3lowSZA.iloc[2])
    assert qc.flagKt.iloc[2]==1 # independent GHI test remains usable without DNI
    assert states.ghi.iloc[0]=='MISSING' and states.bni.iloc[0]=='NOT_TESTED' and states.dhi.iloc[0]=='NOT_TESTED'
    assert states.ghi.iloc[2]=='INVALID' and states.bni.iloc[2]=='MISSING'
    assert s.queue()[0]['start'].endswith('00:02:00Z')
    with pytest.raises(ValueError,match='No change'): apply(s,'ACCEPT',selection=sel(0,1))
    assert len(s.history())==0
    assert np.isnan(raw.ghi_std.iloc[2]) and raw.ghi.iloc[2]==100
    q=s.monthly_quality(); rows={(r['kind'],r['name']):r for r in q['rows']}
    assert rows['missing','ghi']['counts'][0]==1436
    assert rows['partial','ghi']['counts'][0]==1
    assert rows['flag','PPL']['counts'][0]==1 and rows['flag','PPL']['available'][0]==4
    assert rows['flag','Closure']['counts'][0]==0
    assert q['minutes'][0]==1440
    assert ReviewSession.open(s.root).flag_data().equals(qc)
    # HTTP keeps upstream and usable flags separate, and JSON uses null.
    from fastapi.testclient import TestClient
    from bsrn.studio.app import create_app
    client=TestClient(create_app(s)); d=client.get('/api/day/2026-02-01').json()
    assert d['raw']['ghi'][0] is None and d['raw']['flagPPLGHI'][0]==1
    assert d['qc_flags']['flagPPLGHI'][0] is None and d['states']['ghi'][0]=='MISSING'
    assert client.get('/api/state').json()['monthly_quality']==q


def test_missing_codes_from_upstream_if_installed(tmp_path):
    pytest.importorskip('bsrn.dataset')
    from bsrn import BSRNDataset
    from bsrn.archive import LR0100, LR_SPECS
    from bsrn.review.adapters import from_dataset
    n=28*1440; ghi=np.full(n,100.); ghi[0]=-999; std=np.ones(n); std[:2]=-99.9
    ds=BSRNDataset(station_code='RUN',year=2026,month=2,resolution=1,
        lr0100=LR0100(yearMonth='2026-02',ghi_avg=ghi,ghi_std=std,bni_avg=np.full(n,100.),dhi_avg=np.full(n,20.),lwd_avg=np.full(n,350.)))
    s=from_dataset(ds,tmp_path/'upstream-gaps',tests=('ppl',))
    assert s.states().ghi.iloc[0]=='MISSING' and np.isnan(s.flag_data().flagPPLGHI.iloc[0])
    assert np.isnan(s.raw_data().ghi_std.iloc[1]) and s.raw_data().ghi.iloc[1]==100
    assert LR_SPECS['LR0100']['ghi_std']['missing']==-99.9


def test_automatic_override_is_scoped_to_actual_failed_test_cells(session):
    q=session.queue()[0]
    before=session.raw_data()
    e=apply(session,'ACCEPT',selection=sel(1,4,['ghi','bni','dhi']),review_origin='automatic',event_id=q['id'],automatic_test='flagPPLGHI')
    assert e['changes']=={'ghi':[[1,3]]}
    assert e['automatic_tests']==['flagPPLGHI']
    assert session.states().bni.iloc[3]=='INVALID'
    assert session.queue()[0]['status']=='PENDING'
    pd.testing.assert_frame_equal(session.raw_data(),before)
    with pytest.raises(ValueError,match='No change'):
        apply(session,'ACCEPT',selection=sel(1,4,['ghi','bni']),review_origin='automatic',event_id=q['id'],automatic_test='flagPPLGHI')
    with pytest.raises(ValueError,match='outside'):
        apply(session,'ACCEPT',selection=sel(0,4,['ghi']),review_origin='automatic',event_id=q['id'])
    with pytest.raises(ValueError,match='does not belong'):
        apply(session,'REJECT',selection=sel(1,4,['ghi']),review_origin='automatic',event_id=q['id'],automatic_test='flagERLGHI')
    apply(session,'UNDO',target=e['revision']); assert session.states().ghi.iloc[1]=='INVALID'


def test_batch_review_is_atomic_reversible_and_does_not_change_data(session):
    ids=[q['id'] for q in session.queue()]; before=session.states().copy()
    with pytest.raises(ValueError): apply(session,'REVIEW_EVENTS',event_ids=ids+['bad'],comment='Checked')
    with pytest.raises(ValueError): apply(session,'REVIEW_EVENTS',event_ids=[{}],comment='Checked')
    with pytest.raises(ValueError): apply(session,'REVIEW_EVENTS',event_ids=ids)
    assert not session.history()
    e=apply(session,'REVIEW_EVENTS',event_ids=ids,comment='Checked every event')
    assert all(q['status']=='REVIEWED' for q in session.queue())
    pd.testing.assert_frame_equal(before,session.states())
    apply(session,'VALIDATE_DAY',day='2026-02-01')
    apply(session,'UNDO',target=e['revision'])
    assert not session.summary()[0]['validated']
    assert all(q['status']=='PENDING' for q in session.queue())
    apply(session,'REDO',target=e['revision'])
    assert all(q['status']=='REVIEWED' for q in ReviewSession.open(session.root).queue())


def test_edit_manual_flag_is_atomic_and_reversible(session):
    a=apply(session,'REJECT',selection=sel(4,6),comment='first')
    with pytest.raises(ValueError,match='No change'):
        apply(session,'REJECT',selection=sel(4,6),comment='first',replaces=a['revision'])
    with pytest.raises(ValueError,match='manual'):
        apply(session,'RESET',selection=sel(4,6),replaces=a['revision'])
    b=apply(session,'SUSPECT',selection=sel(4,7),comment='revised',replaces=a['revision'])
    assert b['replaces']==a['revision'] and b['changes']=={'ghi':[[4,7]]}
    assert session.states().ghi.iloc[4:7].tolist()==['SUSPECT']*3
    ledger=session.manual_flags()
    assert [x['revision'] for x in ledger]==[b['revision']] and ledger[0]['cells']==3
    with pytest.raises(ValueError,match='no longer active'):
        apply(session,'REJECT',selection=sel(4,6),replaces=a['revision'])
    with pytest.raises(ValueError,match='already'):
        apply(session,'UNDO',target=a['revision'])
    with pytest.raises(ValueError,match='edited'):
        apply(session,'REDO',target=a['revision'])
    apply(session,'UNDO',target=b['revision'])
    assert session.states().ghi.iloc[4:7].tolist()==['INVALID','INVALID','GOOD']
    assert [x['revision'] for x in session.manual_flags()]==[a['revision']]
    assert ReviewSession.open(session.root).states().equals(session.states())


def test_manual_flag_ledger_tracks_cell_ownership(session):
    a=apply(session,'REJECT',selection=sel(4,6,['ghi','dhi']),review_origin='manual')
    b=apply(session,'ACCEPT',selection=sel(5,7,['ghi']))
    n=session.append('ANNOTATE',operator='tester',expected_revision=2,selection=sel(0,1),comment='Cleaning')
    ledger={x['revision']:x for x in session.manual_flags(day='2026-02-01')}
    assert ledger[a['revision']]['runs']=={'ghi':[['2026-02-01T00:04:00Z','2026-02-01T00:05:00Z']],
                                           'dhi':[['2026-02-01T00:04:00Z','2026-02-01T00:06:00Z']]}
    assert ledger[a['revision']]['cells']==3 and ledger[a['revision']]['origin']=='manual'
    assert ledger[b['revision']]['cells']==2 and ledger[b['revision']]['origin']=='legacy'
    assert ledger[n['revision']]['action']=='ANNOTATE' and ledger[n['revision']]['cells']==0
    assert session.manual_flags(day='2026-02-02')==[]


def test_automatic_restore_resets_only_overridden_failed_cells(session):
    q=session.queue()[0]
    e=apply(session,'ACCEPT',selection=sel(1,4,['ghi','bni']),review_origin='automatic',event_id=q['id'])
    assert session.states().ghi.iloc[1:4].tolist()==['GOOD']*3 and session.states().bni.iloc[3]=='GOOD'
    r=apply(session,'RESET',selection=sel(1,4,['ghi','bni']),review_origin='automatic',event_id=q['id'])
    assert r['changes']==e['changes']
    assert session.states().ghi.iloc[1:4].tolist()==['INVALID']*3
    with pytest.raises(ValueError,match='No change'):
        apply(session,'RESET',selection=sel(1,4,['ghi']),review_origin='automatic',event_id=q['id'])
    with pytest.raises(ValueError,match='override'):
        apply(session,'SUSPECT',selection=sel(1,4,['ghi']),review_origin='automatic',event_id=q['id'])


def test_projection_cache_matches_full_replay_and_is_not_exposed(session):
    a=apply(session,'REJECT',selection=sel(4,6)); apply(session,'ACCEPT',selection=sel(1,3))
    apply(session,'UNDO',target=a['revision']); apply(session,'SUSPECT',selection=sel(5,7),replaces=None)
    events=session.history()
    for n in range(len(events)+1):
        cached=session._projection(events[:n]); full=session._compute_projection(events[:n],set())
        assert cached[0].equals(full[0]) and cached[1].equals(full[1])
    s=session.states(); s.iloc[:,:]='GOOD'
    assert session.states().ghi.iloc[5]=='SUSPECT'


def test_anomaly_intervals_cover_exactly_the_flagged_minutes(tmp_path):
    """Singletons, runs and both day boundaries: no extra and no lost minute."""
    idx=pd.date_range('2026-02-01',periods=2880,freq='min',tz='UTC')
    flag=np.zeros(len(idx)); flag[[0,755,757,758,759,1439,1440,2879]]=1
    s=ReviewSession.create(tmp_path/'r',pd.DataFrame({'ghi':100.,'bni':100.,'dhi':20.,'flagPPLGHI':flag},index=idx),'RUN')
    queue=[q for q in s.queue() if q['priority']!='missing']
    assert [(q['start'][8:16],q['minutes']) for q in queue]==[('01T00:00',1),('01T12:35',1),('01T12:37',3),('01T23:59',1),('02T00:00',1),('02T23:59',1)]
    covered=np.concatenate([s._positions(q) for q in queue])
    assert covered.tolist()==np.flatnonzero(flag).tolist()
    # Rejecting the anomaly at 12:35 changes that minute only.
    q=queue[1]; e=apply(s,'REJECT',selection={'start':q['start'],'end':q['end'],'variables':['bni']})
    assert e['affected_cells']==1 and np.flatnonzero(s.states().bni.eq('INVALID')).tolist()==[755]


def test_report_intervals_include_their_last_minute():
    from bsrn.studio.reports import interval
    assert interval('2026-02-01T12:35:00Z','2026-02-01T12:36:00Z')=='2026-02-01T12:35:00Z'
    assert interval('2026-02-01T23:00:00Z','2026-02-02T00:00:00Z')=='2026-02-01T23:00:00Z - 2026-02-01T23:59:00Z'
