"""V26: pooled, settlement-balanced historical temperature residual learning."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import math

CITIES = ('chicago', 'nyc', 'la-coastal', 'miami')
LEADS = (5, 15, 30, 45, 60)


def stamp(value):
    dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if dt.utcoffset() is None:
        raise ValueError('INVALID_POOL_CHRONOLOGY')
    return dt.astimezone(timezone.utc)


def finite(v, lo, hi):
    return type(v) in (int, float) and math.isfinite(v) and lo <= v <= hi


def clip(v, lo, hi):
    return max(lo, min(hi, v))


def training_pool(groups):
    """Exclude all held-out settlement identities, even in other horizons."""
    protected = {}
    candidates = []
    seen = set()
    for group in groups:
        city, lead = group['meta']['city'], group['meta']['lead_minutes']
        if city not in CITIES or lead not in LEADS:
            raise ValueError('INVALID_POOL_GROUP')
        if (city, lead) in seen:
            raise ValueError('DUPLICATE_POOL_GROUP')
        seen.add((city, lead))
        pairs = sorted(group['pairs'], key=lambda pair: stamp(pair[0]['target_utc']))
        times = [stamp(r['target_utc']) for r,p in pairs]
        if len(set(times)) != len(times):
            raise ValueError('DUPLICATE_POOL_TARGET')
        if any(not stamp(r['asof']) < stamp(r['target_utc']) <= stamp(r['checked_at']) for r,p in pairs):
            raise ValueError('INVALID_POOL_CHRONOLOGY')
        split = int(.6*len(pairs))
        if split < len(times):
            protected[city] = min(protected.get(city, times[split]), times[split])
        candidates.extend((city,lead,r,p) for r,p in pairs[:split])
    return [(c,l,r,p) for c,l,r,p in candidates if stamp(r['target_utc']) < protected[c]]


def features(city, lead, row, pred):
    current, mean, sigma = (row.get(k) for k in ('current','mean','sigma'))
    lamp, obs, physical = (pred.get(k) for k in ('v21_delta_f','v23_obs_delta_f','mean_f'))
    if city not in CITIES or lead not in LEADS or not (
            finite(current,-129,159) and finite(mean,-129,159) and finite(sigma,.001,30)
            and finite(lamp,-10,10) and finite(physical,-129,159)):
        return None
    if obs is not None and not finite(obs,-10,10):
        return None
    hour = stamp(row['target_utc']).hour
    trend = mean-current
    norm = lambda x: clip(x/max(.4,sigma),-4.,4.)
    x = (norm(trend),norm(lamp-trend),norm(obs-trend) if obs is not None else 0.)
    h = (lead-30)/30
    return (1.,*x,float(obs is None),norm(physical-mean),
            math.sin(math.tau*hour/24),math.cos(math.tau*hour/24),h,
            *(h*v for v in x),*(float(city==c) for c in CITIES),
            *(float(lead==l) for l in LEADS))


def fit_pooled(pool, cutoff, *, feature_fn=features):
    samples = []
    for city,lead,row,pred in pool:
        if stamp(row['checked_at']) > cutoff:
            continue
        x = feature_fn(city,lead,row,pred)
        if x is None or not finite(row.get('actual'),-129,159):
            continue
        event = (city,stamp(row['target_utc']))
        samples.append((event,x,clip((row['actual']-row['mean'])/row['sigma'],-6.,6.)))
    counts = Counter(e for e,_,_ in samples)
    result = dict(train_rows=len(samples),unique_settlements=len(counts),cutoff=cutoff.isoformat())
    if len(counts)<48:
        return dict(result,status='INSUFFICIENT_EVIDENCE')
    import numpy as np
    X=np.array([x for _,x,_ in samples],dtype=float)
    y=np.array([v for _,_,v in samples],dtype=float)
    weights=np.array([1/counts[e] for e,_,_ in samples],dtype=float)
    robust=np.ones(len(y))
    penalty=np.eye(X.shape[1])*6.
    for _ in range(3):
        w=weights*robust
        beta=np.linalg.solve(X.T@(w[:,None]*X)+penalty,X.T@(w*y))
        errors=y-X@beta
        robust=np.minimum(1.,1.5/np.maximum(abs(errors),1e-9))
    scale=clip(math.sqrt((float(weights@(errors**2))+24.)/(len(counts)+24.)),.5,2.)
    return dict(result,status='FITTED',coefficients=beta.tolist(),sigma_scale=scale)


def forecast_pooled(city,lead,row,pred,base,fit, *, feature_fn=features):
    if fit.get('status')!='FITTED':
        return dict(base)
    x=feature_fn(city,lead,row,pred)
    if x is None or not finite(row.get('strike'),-129,159):
        return dict(base)
    beta=fit['coefficients']
    if len(beta)!=len(x) or not all(finite(v,-100,100) for v in beta) or not finite(fit['sigma_scale'],.5,2.):
        raise ValueError('INVALID_POOL_FIT')
    mu=clip(row['mean']+clip(sum(a*b for a,b in zip(x,beta))*row['sigma'],-6.,6.),-129,159)
    sigma=max(.05,row['sigma']*fit['sigma_scale'])
    probability=.5*math.erfc((row['strike']-mu)/(math.sqrt(2)*sigma))
    w=.75
    mean=(1-w)*base['mean']+w*mu
    variance=(1-w)*base['sigma']**2+w*sigma**2+w*(1-w)*(base['mean']-mu)**2
    return dict(base,mean=mean,sigma=math.sqrt(variance),p=(1-w)*base['p']+w*probability)
