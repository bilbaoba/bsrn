"""Deterministic synthetic example; not a scientific QC simulation."""
import numpy as np
import pandas as pd
from bsrn.review import ReviewSession


def demo(workspace):
    idx = pd.date_range('2026-06-01', '2026-07-01', inclusive='left', freq='min', tz='UTC')
    rng = np.random.default_rng(42)
    h = idx.hour.to_numpy()+idx.minute.to_numpy()/60
    mu = np.maximum(0, np.sin((h-2)/12*np.pi)); daylight = mu > 0
    cloud = np.clip(.85+.13*np.sin(np.arange(len(idx))/19)+rng.normal(0,.04,len(idx)),0,1)
    bni = 930*cloud*daylight; dhi = (80+140*(1-cloud))*mu
    ghi = bni*mu+dhi
    df = pd.DataFrame(dict(ghi=ghi,bni=bni,dhi=dhi,lwd=365+12*np.sin(h/24*2*np.pi),
                           zenith=np.degrees(np.arccos(np.sin((h-2)/12*np.pi))),azimuth=(h*15+30)%360,ghi_clear=1010*mu,bni_clear=930*daylight),index=idx)
    for v in ('ghi','bni','dhi','lwd'):
        df[v+'_avg']=df[v]; df[v+'_min']=df[v]-2; df[v+'_max']=df[v]+2; df[v+'_std']=1.2
    for flag in ('flagPPLGHI','flagERLGHI','flag3lowSZA','flagTracker'):
        df[flag]=0.
    for day in (2,5,10,14,18,25):
        a=pd.Timestamp(f'2026-06-{day:02d}T08:45:00Z'); m=(idx>=a)&(idx<a+pd.Timedelta(minutes=12))
        df.loc[m,'bni'] *= .25; df.loc[m,'flagTracker']=1; df.loc[m,'flag3lowSZA']=1
        a=pd.Timestamp(f'2026-06-{day:02d}T06:12:00Z'); df.loc[a,'ghi']=1700; df.loc[a,'flagPPLGHI']=1
    for v in ('ghi','bni','dhi','lwd'): df[v+'_avg']=df[v]
    # Source gaps are distinct from QC rejections (including a spurious
    # upstream failure where the required input is missing).
    gap=(idx>=pd.Timestamp('2026-06-02T10:00:00Z')) & (idx<pd.Timestamp('2026-06-02T10:40:00Z'))
    df.loc[gap,['ghi','ghi_avg','ghi_min','ghi_max']]=-999
    df.loc[gap,'ghi_std']=-99.9
    df.loc[gap,'flagPPLGHI']=1
    gap2=idx.day==12
    df.loc[gap2,['bni','bni_avg','bni_min','bni_max']]=-999
    df.loc[gap2,'bni_std']=-99.9
    df.loc[(idx.day==9)&(idx.hour==8),'ghi_std']=-99.9
    return ReviewSession.create(workspace,df,'RUN',qc_mode='demo',provenance={'synthetic':True})
