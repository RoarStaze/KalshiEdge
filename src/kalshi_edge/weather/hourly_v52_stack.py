"""V52: pooled residual blending followed by disjoint chronological calibration."""
from collections import Counter
import math
from .hourly_v50_calibration import apply, fit, stamp, IDENTITY


def _key(r):
    return r['city'], stamp(r['target_utc']), r['lead_minutes']


def _mix(r, weight):
    p=apply(r['probabilities']['V30'],IDENTITY)
    q=r['raw_v43a']
    if q is None:return p
    q=apply(q,IDENTITY)
    return (1-weight)*p+weight*q


def _scores(rows, weight):
    counts=Counter(_key(r)[:2] for r in rows)
    br=ll=acc=0.
    for r in rows:
        w=1/counts[_key(r)[:2]];q=_mix(r,weight);y=r['outcome']
        br+=w*(q-y)**2;ll-=w*math.log(max(1e-6,q if y else 1-q))
        acc+=w*((q>=.5)==bool(y))
    n=len(counts)
    return dict(brier=br/n,log_loss=ll/n,accuracy=acc/n) if n else None


def stack(validation, cutoff, final):
    seen=set()
    for r in validation:
        k=_key(r);a=stamp(r['asof']);c=stamp(r['checked_at'])
        if k in seen:raise ValueError('DUPLICATE_STACK_ROW')
        seen.add(k)
        if not a<k[1]<=c<=cutoff:raise ValueError('LATE_STACK_LABEL')
        if k[2] not in (5,15,30,45,60) or r['outcome'] not in (0,1):raise ValueError('INVALID_STACK_ROW')
        _mix(r,0.)
    times=sorted({k[1] for k in seen});early=[];late=[];boundary=None
    if len(times)>=2:
        split=times[min(len(times)-1,max(1,int(.6*len(times))))]
        late=[r for r in validation if _key(r)[1]>=split]
        boundary=min(stamp(r['asof']) for r in late)
        early=[r for r in validation if _key(r)[1]<split and stamp(r['checked_at'])<=boundary]
    weight=0.;base=_scores(early,0.);best=base
    support=len({_key(r)[:2] for r in early if r['raw_v43a'] is not None})
    if support>=48:
        for w in (.25,.5):
            m=_scores(early,w)
            if m['brier']<=base['brier']-.001 and m['log_loss']<base['log_loss'] and m['accuracy']>=base['accuracy']-1e-12 and m['brier']<best['brier']:
                weight=w;best=m
    calibration=[dict(r,probabilities={'V30':_mix(r,weight)}) for r in late]
    params=fit(calibration,cutoff)
    out=[];applied=0
    for r in final:
        k=_key(r);a=stamp(r['asof'])
        if k in seen or not cutoff<=a<k[1] or k[2] not in (5,15,30,45,60):raise ValueError('INVALID_STACK_TEST_ROW')
        seen.add(k);p=_mix(r,weight);q=apply(p,params['short' if k[2]<=15 else 'long']);applied+=int(q!=r['probabilities']['V30'])
        out.append(dict(r,probabilities=dict(r['probabilities'],V52A=p,V52=q)))
    return out,dict(weight=weight,blend_city_hours=support,blend_cutoff=boundary.isoformat() if boundary else None,
                    blend_validation=best,calibration_city_hours=params['validation_city_hours'],parameters=params,applied_pairs=applied)


def evaluate_stack(groups,pool,training_cutoff,selection_cutoff,validation,final):
    from .hourly_v43_lab import fit_lab, probability
    model=fit_lab(pool,training_cutoff);index={}
    for g in groups:
        for r,p in g['pairs']:
            key=(g['meta']['city'],stamp(r['target_utc']),g['meta']['lead_minutes'])
            if key in index:raise ValueError('DUPLICATE_STACK_SOURCE')
            index[key]=(r,p)
    def enrich(item):
        key=_key(item);r,p=index[key]
        if stamp(r['asof'])<training_cutoff or item['outcome']!=r['outcome']:
            raise ValueError('INVALID_STACK_SOURCE')
        return dict(item,asof=r['asof'],checked_at=r['checked_at'],raw_v43a=probability(key[0],key[2],r,p,model,'V43A'))
    return stack([enrich(r) for r in validation],selection_cutoff,[enrich(r) for r in final])
