"""V56: train a direct temperature distribution on dense archived index labels."""
from bisect import bisect_right, bisect_left
from collections import Counter
import math
from .hourly_v54_state import ms, finite

CITIES=('chicago','nyc','la-coastal','miami')
LEADS=(5,15,30,45,60)
MINUTE=60000
HOUR=60*MINUTE


def _features(history,city,lead,cfg,a,t,e,current):
    if city not in CITIES or lead not in LEADS or not 0<t-a<=HOUR or t-a!=lead*MINUTE or not 0<=a-e<=20*MINUTE:
        return None
    times,seq=history.points.get((city,cfg),([],[]))
    lo=bisect_left(times,e-90*MINUTE);hi=bisect_right(times,e)
    points=[(s,v) for s,available,v in seq[lo:hi] if available<=a]
    if len(points)<30 or points[-1][0]!=e or abs(points[-1][1]-current)>1e-6:return None
    if any(y[0]-x[0]>10*MINUTE for x,y in zip(points,points[1:])):return None
    stamps=[s for s,v in points];slopes=[]
    for lag in (5,15,30,60):
        k=bisect_right(stamps,e-lag*MINUTE)-1
        if k<0 or e-lag*MINUTE-stamps[k]>5*MINUTE:return None
        slopes.append(max(-8.,min(8.,(current-points[k][1])*HOUR/(e-stamps[k]))))
    h=(t-e)/HOUR
    if not 0<h<=1.5:return None
    recent=[v for s,v in points if s>=e-30*MINUTE]
    spread=max(recent)-min(recent)
    angle=math.tau*(t% (24*HOUR))/(24*HOUR)
    u,v=math.sin(angle),math.cos(angle)
    trend=tuple(s*h/3 for s in slopes)
    return (1.,h,*trend,(slopes[0]-slopes[-1])*h/3,min(4.,spread/2),
            (current-50)/25,u,v,h*u,h*v,*(float(city==c) for c in CITIES),
            *(h*float(city==c)*z for c in CITIES for z in (u,v)))


def features(history,city,lead,row):
    if not finite(row.get('current'),-129,159):return None
    a,t,e=(ms(row[k]) for k in ('asof','target_utc','index_event_utc'))
    return _features(history,city,lead,row['source_config_version'],a,t,e,row['current'])


def fit_dense(history,cutoff, *, feature_fn=_features, ridge=16.):
    import numpy as np
    end=int(cutoff.timestamp()*1000)
    if cutoff.utcoffset() is None:raise ValueError('NAIVE_DENSE_CUTOFF')
    samples=[];seen=set()
    for (city,cfg),(times,seq) in sorted(history.points.items()):
        for t,available,actual in seq:
            if t>=end:break
            if available>end or t%(15*MINUTE):continue
            for lead in LEADS:
                a=t-lead*MINUTE;k=bisect_right(times,a)-1
                while k>=0 and seq[k][1]>a:k-=1
                if k<0:continue
                e,_,current=seq[k];x=feature_fn(history,city,lead,cfg,a,t,e,current)
                if x is None:continue
                key=(city,t,lead)
                if key in seen:raise ValueError('DUPLICATE_DENSE_LABEL')
                seen.add(key);samples.append(((city,t//HOUR),lead,x,actual-current))
    counts=Counter(s[0] for s in samples);meta=dict(train_rows=len(samples),unique_settlements=len(counts),cutoff=cutoff.isoformat())
    if len(counts)<48:return dict(meta,status='INSUFFICIENT_EVIDENCE')
    X=np.asarray([s[2] for s in samples]);raw=np.asarray([s[3] for s in samples]);y=np.clip(raw,-8.,8.)
    w=np.asarray([1/counts[s[0]] for s in samples]);robust=np.ones(len(y));penalty=np.eye(X.shape[1])*ridge
    for _ in range(3):
        wt=w*robust;beta=np.linalg.solve(X.T@(wt[:,None]*X)+penalty,X.T@(wt*y));err=y-X@beta;robust=np.minimum(1.,1.5/np.maximum(abs(err),1e-9))
    residual=np.clip(raw-X@beta,-8.,8.)
    scales={}
    for lead in LEADS:
        mask=np.asarray([s[1]==lead for s in samples]);mass=float(w[mask].sum())
        if mass>=8:
            prior=(.5+.8*math.sqrt((lead+10)/60))**2
            scales[lead]=math.sqrt(max(.1,(float(w[mask]@(residual[mask]**2))+12*prior)/(mass+12)))
    return dict(meta,status='FITTED',beta=beta.tolist(),scales=scales)


def probability(history,city,lead,row,fit):
    if fit['status']!='FITTED' or lead not in fit['scales'] or not finite(row.get('strike'),-129,159):return None
    x=features(history,city,lead,row)
    if x is None:return None
    delta=max(-8.,min(8.,sum(a*b for a,b in zip(x,fit['beta']))));mu=row['current']+delta
    return .5*math.erfc((row['strike']-mu)/(math.sqrt(2)*fit['scales'][lead]))


def evaluate_dense(history,groups,pool,cutoff,selected_at,validation,final):
    from .hourly_v43_lab import evaluate_lab
    def fitter(_,cutoff):return fit_dense(history,cutoff)
    def predict(city,lead,r,p,fit,version):return probability(history,city,lead,r,fit)
    return evaluate_lab(groups,pool,cutoff,selected_at,validation,final,fitter=fitter,predictor=predict,models=('V56A',),selected_version='V56')
