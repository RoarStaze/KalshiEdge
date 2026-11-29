"""V28: settlement-weighted direct logistic probability correction."""
from collections import Counter
from datetime import datetime, timezone
import math

CITIES = ('chicago', 'nyc', 'la-coastal', 'miami')
LEADS = (5, 15, 30, 45, 60)


def stamp(s):
    t = datetime.fromisoformat(s.replace('Z', '+00:00'))
    if t.utcoffset() is None:
        raise ValueError('INVALID_DIRECT_CHRONOLOGY')
    return t.astimezone(timezone.utc)


def finite(v, lo, hi):
    return type(v) in (int, float) and math.isfinite(v) and lo <= v <= hi


def clip(v, lo, hi):
    return max(lo, min(hi, v))


def logit(p):
    p = clip(p, .001, .999)
    return math.log(p/(1-p))


def features(city, lead, row, pred):
    current, mean, sigma, p = (row.get(k) for k in ('current','mean','sigma','p'))
    lamp, obs, physical = (pred.get(k) for k in ('v21_delta_f','v23_obs_delta_f','mean_f'))
    if city not in CITIES or lead not in LEADS or not (
        finite(current,-129,159) and finite(mean,-129,159) and finite(sigma,.001,30)
        and finite(p,0,1) and finite(lamp,-10,10) and finite(physical,-129,159)):
        return None
    if obs is not None and not finite(obs,-10,10):
        return None
    norm = lambda v: clip(v/max(.4,sigma),-4,4)
    h = (lead-30)/30
    hour = stamp(row['target_utc']).hour
    a,b,c = norm(mean-current),norm(current+lamp-mean),norm(current+obs-mean) if obs is not None else 0.
    return (1.,a,b,c,float(obs is None),norm(physical-mean),h,h*b,h*c,
            math.sin(math.tau*hour/24),math.cos(math.tau*hour/24),
            *(float(city==v) for v in CITIES),*(float(lead==v) for v in LEADS))


def fit_direct(pool, cutoff):
    samples = []
    for city,lead,r,p in pool:
        if not stamp(r['asof']) < stamp(r['target_utc']) <= stamp(r['checked_at']):
            raise ValueError('INVALID_DIRECT_CHRONOLOGY')
        if stamp(r['checked_at']) > cutoff:
            continue
        x = features(city,lead,r,p)
        if x is not None and r.get('outcome') in (0,1):
            samples.append(((city,stamp(r['target_utc'])),x,logit(r['p']),r['outcome']))
    counts = Counter(e for e,_,_,_ in samples)
    result = dict(train_rows=len(samples),unique_settlements=len(counts),cutoff=cutoff.isoformat())
    if len(counts)<48:
        return dict(result,status='INSUFFICIENT_EVIDENCE')
    import numpy as np
    X=np.array([x for _,x,_,_ in samples],dtype=float)
    offset=np.array([o for _,_,o,_ in samples],dtype=float)
    y=np.array([v for _,_,_,v in samples],dtype=float)
    w=np.array([1/counts[e] for e,_,_,_ in samples],dtype=float)
    if min(w@y,w@(1-y))<8:
        return dict(result,status='INSUFFICIENT_EVIDENCE')
    beta=np.zeros(X.shape[1]); ridge=8.
    def loss(b):
        z=offset+X@b
        return float(w@(np.logaddexp(0,z)-y*z)+ridge/2*(b@b))
    for _ in range(8):
        q=1/(1+np.exp(-np.clip(offset+X@beta,-40,40)))
        grad=X.T@(w*(q-y))+ridge*beta
        H=X.T@((w*q*(1-q))[:,None]*X)+ridge*np.eye(X.shape[1])
        step=np.linalg.solve(H,grad)
        before=loss(beta)
        for factor in (1.,.5,.25,.125,.0625):
            candidate=beta-factor*step
            if loss(candidate)<=before:
                beta=candidate
                break
    return dict(result,status='FITTED',coefficients=beta.tolist())


def forecast_direct(city,lead,row,pred,base,fit):
    if fit.get('status')!='FITTED':
        return dict(base)
    x=features(city,lead,row,pred)
    if x is None or not finite(base.get('p'),0,1):
        return dict(base)
    beta=fit['coefficients']
    if len(beta)!=len(x) or not all(finite(v,-100,100) for v in beta):
        raise ValueError('INVALID_DIRECT_FIT')
    z=clip(logit(row['p'])+sum(a*b for a,b in zip(x,beta)),-40,40)
    probability=1/(1+math.exp(-z))
    return dict(base,p=.25*base['p']+.75*probability)
