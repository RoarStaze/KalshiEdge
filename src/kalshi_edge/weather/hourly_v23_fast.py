"""Fast historical challenger using already archived station tendencies only."""
from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from datetime import datetime, timedelta


def utc(value):
    t=datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.utcoffset() is None:
        raise ValueError('NAIVE_TIME')
    return t


def observed_delta(evidence, weights, anchor):
    """Weighted recent ASOS slope, anchored to the canonical index event."""
    asof,target=utc(evidence['asof']),utc(evidence['target'])
    if not anchor<=asof<target or not timedelta(0)<target-anchor<=timedelta(hours=2):
        raise ValueError('OBSERVATION_CHRONOLOGY')
    if not weights or any(not math.isfinite(w) or w<=0 for w in weights.values()) or abs(sum(weights.values())-1)>1e-5:
        raise ValueError('INVALID_WEIGHTS')
    slopes=[]
    for station,w in weights.items():
        history=[]
        for point in evidence['observations'].get(station,[]):
            event,received=utc(point['event']),utc(point['received'])
            if not event<=received<=asof:
                raise ValueError('OBSERVATION_CHRONOLOGY')
            temp=point['temp_f']
            if type(temp) not in (int,float) or not math.isfinite(temp) or not -129<=temp<=140:
                raise ValueError('INVALID_OBSERVATION')
            history.append((event,temp))
        history.sort(reverse=True)
        if not history or asof-history[0][0]>timedelta(minutes=90):
            continue
        event,temp=history[0]
        for older,old in history[1:]:
            gap=(event-older).total_seconds()/60
            if 15<=gap<=120:
                slope=max(-5.,min(5.,(temp-old)*60/gap))
                slopes.append((w,slope));break
    coverage=sum(w for w,_ in slopes)
    if coverage<.6-1e-9:
        return None
    change=sum(w*s for w,s in slopes)/coverage*(target-anchor).total_seconds()/3600
    return max(-10.,min(10.,change))


def forecast_fast(row,pred,base,fit):
    w=fit['weight']; a=fit['obs_share']; scale=fit['scale']
    if not (0<=w<=1 and 0<=a<=1 and .5<=scale<=2):
        raise ValueError('INVALID_FAST_FIT')
    if not w:
        return dict(base)
    lamp,obs=pred.get('v21_delta_f'),pred.get('v23_obs_delta_f')
    needed=[x for x,share in ((lamp,1-a),(obs,a)) if share>0]
    if any(type(x) not in (int,float) or not math.isfinite(x) or abs(x)>10 for x in needed):
        return dict(base)
    delta=(1-a)*(lamp if a<1 else 0.)+a*(obs if a>0 else 0.)
    mu=max(-129.,min(159.,row['current']+delta))
    s=row['sigma']*scale
    p=.5*math.erfc((row['strike']-mu)/(math.sqrt(2)*s))
    mean=(1-w)*base['mean']+w*mu
    variance=(1-w)*base['sigma']**2+w*s*s+w*(1-w)*(base['mean']-mu)**2
    return dict(base,mean=mean,sigma=math.sqrt(variance),p=(1-w)*base['p']+w*p)


def coverage(pred,fit):
    a=fit['obs_share']
    return all(type(x) in (int,float) and math.isfinite(x) and abs(x)<=10
               for x,share in ((pred.get('v21_delta_f'),1-a),(pred.get('v23_obs_delta_f'),a)) if share>0)


def fit_fast(rows):
    """Fixed small grid, training labels only, sparse candidates excluded."""
    baseline=dict(weight=0.,obs_share=0.,scale=1.)
    if len(rows)<48:
        return baseline
    options=[baseline]
    for a in (0.,.25,.5,.75,1.):
        if sum(coverage(p,dict(obs_share=a)) for _,p,_ in rows)<48:
            continue
        for s in (.7,1.,1.3):
            options.extend(dict(weight=w,obs_share=a,scale=s) for w in (.25,.5,.75,1.))
    def loss(fit):
        w=fit['weight']
        return (sum((forecast_fast(r,p,b,fit)['p']-r['outcome'])**2 for r,p,b in rows)/len(rows)
                +.002*w*w+.001*(fit['scale']-1)**2)
    return min(options,key=lambda f:(loss(f),f['weight']))


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)


def write_pairs(path,identity,payload):
    record=dict(schema='V23_PAIRS_V1',identity=identity,payload=payload)
    digest=hashlib.sha256(canonical(record).encode()).hexdigest()
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as f:
            temp=f.name;f.write(canonical(dict(record,sha256=digest)))
        os.replace(temp,path)
    finally:
        if temp and os.path.exists(temp): os.unlink(temp)


def read_pairs(path,identity):
    if path.stat().st_size>100_000_000:
        raise ValueError('OVERSIZED_PAIR_CACHE')
    record=json.loads(path.read_text(encoding='utf-8'))
    digest=record.pop('sha256',None)
    if (record.get('schema')!='V23_PAIRS_V1' or record.get('identity')!=identity
            or hashlib.sha256(canonical(record).encode()).hexdigest()!=digest):
        raise ValueError('PAIR_CACHE_IDENTITY_OR_DIGEST')
    return record['payload']
