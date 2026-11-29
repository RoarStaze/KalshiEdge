"""Small robust temperature-residual model for the frozen historical feature cache."""
from __future__ import annotations

import math
from datetime import datetime, timezone

MIN_TRAIN = 48
RIDGE = 6.
BLEND = .75


def valid(x, lo, hi):
    return type(x) in (int, float) and math.isfinite(x) and lo <= x <= hi


def clip(x, lo, hi):
    return max(lo, min(hi, x))


def features(row, pred):
    """Only forecast-time inputs; neither strike nor outcome trains temperature."""
    current, mean, sigma = (row.get(k) for k in ('current', 'mean', 'sigma'))
    lamp, obs = pred.get('v21_delta_f'), pred.get('v23_obs_delta_f')
    physical = pred.get('mean_f')
    if not (valid(current,-129,159) and valid(mean,-129,159) and valid(sigma,.001,30)
            and valid(lamp,-10,10) and valid(physical,-129,159)):
        return None
    if obs is not None and not valid(obs,-10,10):
        return None
    try:
        target = datetime.fromisoformat(row['target_utc'].replace('Z','+00:00'))
        if target.utcoffset() is None:
            return None
        hour = target.astimezone(timezone.utc).hour
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    trend = mean-current
    norm = lambda x: clip(x/max(.4,sigma),-4.,4.)
    return (1., norm(trend), norm(lamp-trend), norm(obs-trend) if obs is not None else 0.,
            float(obs is None), norm(physical-mean), math.sin(math.tau*hour/24),
            math.cos(math.tau*hour/24))


def fit_residual(pairs):
    """Three fixed robust ridge iterations; caller supplies only training labels."""
    samples = []
    for row,pred in pairs:
        x = features(row,pred)
        if x is not None and valid(row.get('actual'),-129,159):
            y = (row['actual']-row['mean'])/row['sigma']
            samples.append((x,clip(y,-6.,6.)))
    n = len(samples)
    if n < MIN_TRAIN:
        return dict(status='INSUFFICIENT_EVIDENCE',train_available=n)
    import numpy as np
    X = np.array([x for x,_ in samples],dtype=float)
    y = np.array([y for _,y in samples],dtype=float)
    penalty = np.eye(X.shape[1])*RIDGE
    w = np.ones(n)
    for _ in range(3):
        beta = np.linalg.solve(X.T @ (w[:,None]*X)+penalty, X.T @ (w*y))
        errors = y-X@beta
        w = np.minimum(1.,1.5/np.maximum(np.abs(errors),1e-9))
    # Shrink the estimated residual scale toward the incumbent uncertainty.
    scale = clip(math.sqrt((float(errors@errors)+24.)/(n+24.)),.5,2.)
    return dict(status='FITTED',train_available=n,coefficients=beta.tolist(),sigma_scale=scale)


def predict_residual(row,pred,fit):
    if fit.get('status')!='FITTED':
        return None
    x = features(row,pred)
    if x is None or not valid(row.get('strike'),-129,159):
        return None
    coefficients=fit['coefficients']
    if len(coefficients)!=len(x) or not all(valid(v,-100,100) for v in coefficients):
        raise ValueError('INVALID_RESIDUAL_FIT')
    if not valid(fit['sigma_scale'],.5,2.):
        raise ValueError('INVALID_RESIDUAL_SCALE')
    change=clip(sum(a*b for a,b in zip(x,coefficients))*row['sigma'],-6.,6.)
    mean=clip(row['mean']+change,-129.,159.)
    sigma=max(.05,row['sigma']*fit['sigma_scale'])
    p=.5*math.erfc((row['strike']-mean)/(math.sqrt(2)*sigma))
    return dict(mean=mean,sigma=sigma,p=p)


def forecast_residual(row,pred,base,fit):
    candidate=predict_residual(row,pred,fit)
    if candidate is None:
        return dict(base)
    w=BLEND
    mean=(1-w)*base['mean']+w*candidate['mean']
    sigma=math.sqrt((1-w)*base['sigma']**2+w*candidate['sigma']**2+
                    w*(1-w)*(base['mean']-candidate['mean'])**2)
    return dict(base,mean=mean,sigma=sigma,p=(1-w)*base['p']+w*candidate['p'])
