"""V46: constrained direct temperature ensemble on protected training donors."""
from collections import Counter
from itertools import product
import math
from .hourly_v43_lab import stamp, finite, clip, CITIES, LEADS, evaluate_lab

MODELS=('V46A','V46B')


def components(city,lead,r,p):
    cur,mean,sigma=(r.get(k) for k in ('current','mean','sigma'))
    lamp,obs,physical=(p.get(k) for k in ('v21_delta_f','v23_obs_delta_f','mean_f'))
    if city not in CITIES or lead not in LEADS or not (finite(cur,-129,159) and finite(mean,-129,159) and finite(sigma,.001,30) and finite(lamp,-10,10) and finite(physical,-129,159)):
        return None
    if obs is not None and not finite(obs,-10,10):return None
    return (mean,cur,cur+lamp,mean if obs is None else cur+obs,physical)


def fit_ensemble(pool,cutoff):
    import numpy as np
    samples=[];seen=set()
    for city,lead,r,p in pool:
        t,c,a=(stamp(r[k]) for k in ('target_utc','checked_at','asof'))
        if not a<t<=c:raise ValueError('INVALID_ENSEMBLE_CHRONOLOGY')
        if c>cutoff:continue
        event=(city,t);key=(*event,lead)
        if key in seen:raise ValueError('DUPLICATE_ENSEMBLE_DONOR')
        seen.add(key);x=components(city,lead,r,p)
        if x is not None and finite(r.get('actual'),-129,159):samples.append((event,lead,x,r['actual'],r['sigma']))
    n=len({s[0] for s in samples});meta=dict(train_rows=len(samples),unique_settlements=n,cutoff=cutoff.isoformat())
    if n<48:return dict(meta,status='INSUFFICIENT_EVIDENCE')
    grid=np.asarray([w for w in product(range(5),repeat=5) if sum(w)==4],dtype=float)/4
    def fit(rows,prior,penalty):
        counts=Counter(s[0] for s in rows);w=np.asarray([1/counts[s[0]] for s in rows]);mass=float(w.sum())
        X=np.asarray([s[2] for s in rows]);y=np.asarray([s[3] for s in rows]);sigma=np.asarray([s[4] for s in rows])
        err=X@grid.T-y[:,None];a=np.abs(err)
        huber=np.where(a<=1.5,.5*err**2,1.5*(a-.75))
        loss=w@huber+penalty*np.sum((grid-prior)**2,axis=1)
        best=grid[int(np.argmin(loss))];res=np.clip((y-X@best)/sigma,-6,6)
        scale=math.sqrt(clip((float(w@(res**2))+48)/(mass+48),.25,4.))
        return dict(weights=best.tolist(),scale=scale,unique_settlements=len(counts))
    global_fit=fit(samples,np.asarray([1.,0.,0.,0.,0.]),8.)
    local={'global':global_fit}
    for name,rows in [('short',[s for s in samples if s[1]<=15]),('long',[s for s in samples if s[1]>15])]:
        if len({s[0] for s in rows})>=48:local[name]=fit(rows,np.asarray(global_fit['weights']),24.)
    return dict(meta,status='FITTED',models={'V46A':{'global':global_fit},'V46B':local})


def probability(city,lead,r,p,fit,version):
    if version not in MODELS:raise ValueError('UNKNOWN_ENSEMBLE_MODEL')
    if fit.get('status')!='FITTED' or not finite(r.get('strike'),-129,159):return None
    x=components(city,lead,r,p)
    if x is None:return None
    m=fit['models'][version];entry=m.get('short' if lead<=15 else 'long',m['global'])
    mean=sum(w*v for w,v in zip(entry['weights'],x));sigma=max(.05,r['sigma']*entry['scale'])
    return .5*math.erfc((r['strike']-mean)/(math.sqrt(2)*sigma))


def evaluate_ensemble(groups,pool,cutoff,selected_at,validation,final):
    return evaluate_lab(groups,pool,cutoff,selected_at,validation,final,fitter=fit_ensemble,
                        predictor=probability,models=MODELS,selected_version='V46')
