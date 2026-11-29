"""Historical same-cycle LAMP temperature tendency, anchored to the index."""
from __future__ import annotations

import math
from datetime import timedelta


def tendency(mos, weights, run, target, anchor):
    """Interpolate an already-issued forecast at the actual index event time.

    All member temperatures must be from the exact same model run; a missing
    earlier valid hour is not replaced by a different cycle or actual reading.
    Constant station offsets cancel in the temperature difference.
    """
    if not run <= anchor < target or target-anchor > timedelta(hours=2):
        return None
    if not weights or abs(sum(weights.values())-1.) > 1e-5:
        raise ValueError('INVALID_TENDENCY_WEIGHTS')
    lo=anchor.replace(minute=0,second=0,microsecond=0)
    hi=lo+timedelta(hours=1) if anchor!=lo else lo
    alpha=(anchor-lo).total_seconds()/3600.
    delta=0.
    for sid,w in weights.items():
        if not math.isfinite(w) or w<=0:
            raise ValueError('INVALID_TENDENCY_WEIGHT')
        station=mos.get(sid[:-2],{})
        values=[station.get(t,{}).get(run) for t in (lo,hi,target)]
        if any(type(v) not in (int,float) or not math.isfinite(v) or not -129<=v<=140 for v in values):
            return None
        a,b,c=values
        delta+=w*(c-((1-alpha)*a+alpha*b))
    return max(-10.,min(10.,delta))


def tendency_forecast(row,pred,w):
    if not math.isfinite(w) or not 0<=w<=1:
        raise ValueError('INVALID_TENDENCY_BLEND')
    delta=pred.get('v21_delta_f')
    if w==0 or delta is None:
        return dict(row)
    if type(delta) not in (float,int) or not math.isfinite(delta) or abs(delta)>10:
        raise ValueError('INVALID_TENDENCY_DELTA')
    a,s=row['mean'],row['sigma']
    b=max(-129.,min(159.,row['current']+delta))
    p=.5*math.erfc((row['strike']-b)/(math.sqrt(2)*s))
    mu=(1-w)*a+w*b
    sigma=math.sqrt(s*s+w*(1-w)*(a-b)**2)
    return dict(row,mean=mu,sigma=sigma,p=(1-w)*row['p']+w*p)


def fit_tendency(pairs):
    usable=[(r,p) for r,p in pairs if p.get('v21_delta_f') is not None]
    if len(usable)<48:
        return 0.
    def loss(w):
        return sum((tendency_forecast(r,p,w)['p']-r['outcome'])**2 for r,p in usable)/len(usable)+.002*w*w
    return min((0.,.1,.25,.5,.75,1.),key=lambda w:(loss(w),w))
