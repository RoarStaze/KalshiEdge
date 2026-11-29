"""V55: timestamp-gated airport atmospheric features, historical research only."""
from bisect import bisect_right
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta, timezone
import io
import math
from statistics import mean

FIELDS=('tmpf','dwpf','drct','sknt','mslp','skyc1','skyc2','skyc3','skyc4')
CITIES=('chicago','nyc','la-coastal','miami')
SKY={'CLR':0.,'SKC':0.,'FEW':.2,'SCT':.4,'BKN':.75,'OVC':1.,'VV':1.}


def stamp(value):
    t=datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.utcoffset() is None:raise ValueError('NAIVE_ATMOSPHERE_TIME')
    return t.astimezone(timezone.utc)


def number(value,lo,hi):
    try:v=float(value)
    except (ValueError,TypeError):return None
    return v if math.isfinite(v) and lo<=v<=hi else None


def parse(raw,stations):
    reader=csv.DictReader(io.StringIO(raw.lstrip('\ufeff')))
    if not {'station','valid',*FIELDS}<=set(reader.fieldnames or ()):raise ValueError('ATMOSPHERE_SCHEMA')
    result=defaultdict(dict);conflicts=set()
    for r in reader:
        s=r['station'];s='K'+s if len(s)==3 else s
        if s not in stations:raise ValueError('ATMOSPHERE_IDENTITY')
        t=datetime.strptime(r['valid'],'%Y-%m-%d %H:%M').replace(tzinfo=timezone.utc)
        temp,dew,dr,sp,pressure=(number(r[k],lo,hi) for k,lo,hi in [('tmpf',-129,159),('dwpf',-129,159),('drct',0,360),('sknt',0,150),('mslp',850,1100)])
        sky=[SKY[r[k]] for k in FIELDS[5:] if r[k] in SKY]
        if temp is None or dew is None or sp is None or (dr is None and sp!=0) or dew>temp+2:continue
        angle=math.radians(dr or 0);v=(max(0.,temp-dew),sp*math.sin(angle),sp*math.cos(angle),sp,pressure,max(sky) if sky else None)
        if t in result[s] and result[s][t]!=v:conflicts.add((s,t))
        result[s][t]=v
    for s,t in conflicts:result[s].pop(t,None)
    return {s:sorted(v.items()) for s,v in result.items()}


class History:
    def __init__(self,rows):
        self.rows={s:([t for t,v in seq],seq) for s,seq in rows.items()}

    def features(self,city,lead,r,p):
        stations=p.get('station_predictions_f')
        if city not in CITIES or not isinstance(stations,dict) or len(stations)<2:return None
        a,t=stamp(r['asof']),stamp(r['target_utc'])
        if not a<t:return None
        cutoff=a-timedelta(minutes=10);values=[]
        for s in stations:
            if not isinstance(s,str) or len(s)!=6 or not s.startswith('K') or not s.endswith('1M'):return None
            times,seq=self.rows.get(s[:-2],([],[]));i=bisect_right(times,cutoff)-1
            if i<0 or a-times[i]>timedelta(minutes=90):continue
            event,v=seq[i];j=bisect_right(times,event-timedelta(minutes=60))-1
            trend=None
            if j>=0 and event-times[j]<=timedelta(hours=3) and v[4] is not None and seq[j][1][4] is not None:
                trend=(v[4]-seq[j][1][4])/((event-times[j]).total_seconds()/3600)
            values.append((*v,trend))
        if len(values)<max(2,math.ceil(len(stations)/2)):return None
        dew,e,n,speed=(mean(v[i] for v in values) for i in range(4))
        pressure=[v[4] for v in values if v[4] is not None];cloud=[v[5] for v in values if v[5] is not None];trend=[v[6] for v in values if v[6] is not None]
        x=(min(dew/20,4.),e/10,n/10,speed/10,(mean(pressure)-1013.25)/15 if pressure else 0.,float(not pressure),mean(cloud) if cloud else 0.,float(not cloud),max(-4.,min(4.,mean(trend))) if trend else 0.,float(not trend))
        h=lead/60;hour=t.hour+t.minute/60;diurnal=(math.sin(math.tau*hour/24),math.cos(math.tau*hour/24))
        return (*x,1.,h,*diurnal,*(h*v for v in x),*(float(city==c)*v for c in CITIES for v in x[:4]))


def fit_model(history,pool,cutoff):
    import numpy as np
    samples=[];seen=set()
    for city,lead,r,p in pool:
        t,a,c=(stamp(r[k]) for k in ('target_utc','asof','checked_at'))
        if not a<t<=c:raise ValueError('INVALID_ATMOSPHERE_CHRONOLOGY')
        if c>cutoff:continue
        event=(city,t);key=(*event,lead)
        if key in seen:raise ValueError('DUPLICATE_ATMOSPHERE_DONOR')
        seen.add(key);x=history.features(city,lead,r,p)
        if x is not None and number(r.get('actual'),-129,159) is not None and number(r.get('mean'),-129,159) is not None and number(r.get('sigma'),.001,30) is not None:samples.append((event,x,r['actual']-r['mean'],r['sigma']))
    counts=Counter(s[0] for s in samples);meta=dict(train_rows=len(samples),unique_settlements=len(counts))
    if len(counts)<48:return dict(meta,status='INSUFFICIENT_EVIDENCE')
    X=np.asarray([s[1] for s in samples]);raw=np.asarray([s[2] for s in samples]);sig=np.asarray([s[3] for s in samples]);y=np.clip(raw,-6,6)
    w=np.asarray([1/counts[s[0]] for s in samples]);robust=np.ones(len(y));penalty=np.eye(X.shape[1])*16
    for _ in range(3):
        wt=w*robust;beta=np.linalg.solve(X.T@(wt[:,None]*X)+penalty,X.T@(wt*y));err=y-X@beta;robust=np.minimum(1.,1.5/np.maximum(abs(err),1e-9))
    res=np.clip((raw-X@beta)/sig,-6,6);scale=math.sqrt(max(.25,min(4.,(float(w@(res**2))+48)/(float(w.sum())+48))))
    return dict(meta,status='FITTED',beta=beta.tolist(),scale=scale)


def probability(history,city,lead,r,p,fit):
    if fit['status']!='FITTED' or any(number(r.get(k),lo,hi) is None for k,lo,hi in [('mean',-129,159),('sigma',.001,30),('strike',-129,159)]):return None
    x=history.features(city,lead,r,p)
    if x is None:return None
    delta=max(-6.,min(6.,sum(a*b for a,b in zip(x,fit['beta']))));mu=r['mean']+delta;sig=max(.05,r['sigma']*fit['scale'])
    return .5*math.erfc((r['strike']-mu)/(math.sqrt(2)*sig))


def evaluate_atmosphere(history,groups,pool,cutoff,selected_at,validation,final):
    from .hourly_v43_lab import evaluate_lab
    def fitter(pool,cutoff):return fit_model(history,pool,cutoff)
    def predict(city,lead,r,p,fit,version):return probability(history,city,lead,r,p,fit)
    return evaluate_lab(groups,pool,cutoff,selected_at,validation,final,fitter=fitter,predictor=predict,models=('V55A',),selected_version='V55')
