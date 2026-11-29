"""V48: spatial structure of cached constituent airport forecasts."""
from collections import Counter, defaultdict
import math
import re
from statistics import mean
from .hourly_v43_lab import stamp, finite, clip, inputs, evaluate_lab

MODELS=('V48A','V48B')


def spatial(city,lead,r,p):
    base=inputs(city,lead,r,p,'V43A')
    station=p.get('station_predictions_f');cfg=r.get('source_config_version')
    observed=p.get('observed_weight');anchor=p.get('anchor_adjustment_f')
    if (base is None or not isinstance(cfg,str) or not cfg or not isinstance(station,dict)
            or not 3<=len(station)<=20 or not finite(observed,0,1) or not finite(anchor,-4,4)
            or any(not isinstance(k,str) or not re.fullmatch(r'K[A-Z0-9]{3}1M',k) or not finite(v,-129,159) for k,v in station.items())):
        return None
    members=tuple(sorted(station));avg=mean(station.values());dev=[station[s]-avg for s in members]
    spread=math.sqrt(mean(d*d for d in dev));asym=mean(d**3 for d in dev)/max(1.,spread)**3
    x=(*base[0],clip(spread/3,0,4),clip((max(dev)-min(dev))/6,0,4),clip(asym,-3,3),
       clip((avg-p['mean_f'])/3,-4,4),1-observed,anchor/2)
    key=(city,cfg,members)
    return x,key,tuple(clip(d/2,-4,4) for d in dev)


def design(feature,blocks,version):
    x,key,dev=feature
    if version=='V48A':return x
    if key not in blocks:return None
    return (*x,*(d for k,n in blocks.items() for d in (dev if k==key else (0.,)*n)))


def fit_spatial(pool,cutoff):
    import numpy as np
    samples=[];seen=set();membership=defaultdict(set)
    for city,lead,r,p in pool:
        target,checked,asof=(stamp(r[k]) for k in ('target_utc','checked_at','asof'))
        if not asof<target<=checked:raise ValueError('INVALID_SPATIAL_CHRONOLOGY')
        if checked>cutoff:continue
        event=(city,target);key=(*event,lead)
        if key in seen:raise ValueError('DUPLICATE_SPATIAL_DONOR')
        seen.add(key);f=spatial(city,lead,r,p)
        if f is None or not finite(r.get('actual'),-129,159):continue
        samples.append((event,f,r['actual']-r['mean'],r['sigma']));membership[f[1]].add(event)
    counts=Counter(s[0] for s in samples)
    meta=dict(train_rows=len(samples),unique_settlements=len(counts),cutoff=cutoff.isoformat())
    if len(counts)<48:return dict(meta,status='INSUFFICIENT_EVIDENCE')
    blocks={k:len(k[2]) for k in sorted(membership) if len(membership[k])>=32}
    models={}
    for version in MODELS:
        rows=[s for s in samples if design(s[1],blocks,version) is not None]
        counts=Counter(s[0] for s in rows)
        if len(counts)<48:continue
        X=np.asarray([design(s[1],blocks,version) for s in rows]);raw=np.asarray([s[2] for s in rows]);sigma=np.asarray([s[3] for s in rows]);y=np.clip(raw,-6,6)
        w=np.asarray([1/counts[s[0]] for s in rows]);robust=np.ones(len(y))
        penalty=np.full(X.shape[1],12.);penalty[len(rows[0][1][0]):]=24.
        for _ in range(3):
            wt=w*robust;beta=np.linalg.solve(X.T@(wt[:,None]*X)+np.diag(penalty),X.T@(wt*y))
            errors=y-X@beta;robust=np.minimum(1.,1.5/np.maximum(abs(errors),1e-9))
        residual=np.clip((raw-X@beta)/sigma,-6,6)
        scale=math.sqrt(clip((float(w@(residual**2))+48)/(float(w.sum())+48),.25,4.))
        models[version]=dict(beta=beta.tolist(),scale=scale)
    return dict(meta,status='FITTED',models=models,blocks=blocks)


def probability(city,lead,r,p,fit,version):
    if version not in MODELS:raise ValueError('UNKNOWN_SPATIAL_MODEL')
    if fit.get('status')!='FITTED' or version not in fit['models'] or not finite(r.get('strike'),-129,159):return None
    f=spatial(city,lead,r,p)
    if f is None:return None
    x=design(f,fit['blocks'],version)
    if x is None:return None
    m=fit['models'][version];delta=sum(a*b for a,b in zip(x,m['beta']))
    mu=clip(r['mean']+clip(delta,-6,6),-129,159);sigma=max(.05,r['sigma']*m['scale'])
    return .5*math.erfc((r['strike']-mu)/(math.sqrt(2)*sigma))


def evaluate_spatial(groups,pool,cutoff,selected_at,validation,final):
    return evaluate_lab(groups,pool,cutoff,selected_at,validation,final,fitter=fit_spatial,
                        predictor=probability,models=MODELS,selected_version='V48')
