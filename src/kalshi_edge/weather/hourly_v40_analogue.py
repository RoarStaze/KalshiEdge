"""V40: conditional analogue error distributions on protected historical donors."""
from collections import Counter, defaultdict
import math
from .hourly_v26_pooled import features, stamp, finite, clip

# Fixed metric: standardized trend, disagreement, missingness, time, lead,
# and city identity. Never tune these weights on the evaluation windows.
METRIC=(0.,1.,1.,.5,.5,.5,.25,.25,1.,.25,.25,.25,1.,1.,1.,1.,.2,.2,.2,.2,.2)


def fit_analogue(pool,cutoff):
    samples=[];seen=set()
    for city,lead,r,p in pool:
        target=stamp(r['target_utc']);checked=stamp(r['checked_at'])
        if not stamp(r['asof'])<target<=checked:
            raise ValueError('INVALID_ANALOGUE_CHRONOLOGY')
        if checked>cutoff:continue
        key=(city,lead,target)
        if key in seen:raise ValueError('DUPLICATE_ANALOGUE_DONOR')
        seen.add(key)
        x=features(city,lead,r,p)
        if x is not None and finite(r.get('actual'),-129,159):
            samples.append(((city,target),x,clip((r['actual']-r['mean'])/r['sigma'],-6.,6.)))
    counts=Counter(e for e,_,_ in samples)
    fit=dict(train_rows=len(samples),unique_settlements=len(counts),cutoff=cutoff.isoformat())
    if len(counts)<48:return dict(fit,status='INSUFFICIENT_EVIDENCE')
    ids={e:i for i,e in enumerate(counts)}
    return dict(fit,status='FITTED',x=[x for _,x,_ in samples],errors=[y for _,_,y in samples],
                weights=[1/counts[e] for e,_,_ in samples],events=[ids[e] for e,_,_ in samples])


def analogue_probability(city,lead,r,p,fit):
    if fit.get('status')!='FITTED':return None
    x=features(city,lead,r,p)
    if x is None or not finite(r.get('strike'),-129,159):return None
    import numpy as np
    distance=np.sum((np.asarray(fit['x'])-x)**2*np.asarray(METRIC),axis=1)
    w=np.asarray(fit['weights'])*np.exp(-distance/(2*1.5**2))
    event_w=np.bincount(fit['events'],weights=w)
    total=float(w.sum())
    if total<8 or total**2/max(float(event_w@event_w),1e-12)<12:return None
    threshold=(r['strike']-r['mean'])/r['sigma']
    # Smooth empirical residual survival with a fixed logistic kernel.
    survival=1/(1+np.exp(-np.clip((np.asarray(fit['errors'])-threshold)/.4,-40,40)))
    return float(w@survival/total)


def _metrics(rows):
    n=len(rows)
    if not n:return None
    return dict(brier=sum((p-y)**2 for p,y in rows)/n,
                log_loss=sum(-math.log(clip(p if y else 1-p,1e-6,1-1e-6)) for p,y in rows)/n,
                accuracy=sum((p>=.5)==bool(y) for p,y in rows)/n)


def evaluate_fold(groups,pool,cutoff,selected_at,validation,final, *, fitter=fit_analogue, predictor=analogue_probability, version="V40"):
    """Select against V30 using earlier validation rows only; retain all test rows."""
    fit=fitter(pool,cutoff)
    index={(g['meta']['city'],g['meta']['lead_minutes'],stamp(r['target_utc'])):(r,p)
           for g in groups for r,p in g['pairs']}
    def lookup(item):
        key=(item['city'],item['lead_minutes'],stamp(item['target_utc']))
        r,p=index[key]
        return key,r,p
    def blend(item):
        key,r,p=lookup(item);base=item['probabilities']['V30']
        q=predictor(key[0],key[1],r,p,fit)
        return (base if q is None else .5*base+.5*q),q is not None
    by=defaultdict(list)
    for item in validation:
        key,r,p=lookup(item)
        if stamp(r['checked_at'])>selected_at or stamp(r['target_utc'])<cutoff:
            raise ValueError('INVALID_ANALOGUE_VALIDATION')
        if item['outcome']!=r['outcome']:raise ValueError('ANALOGUE_VALIDATION_LABEL_MISMATCH')
        by[key[:2]].append(item)
    choices={};audit=[]
    for key,items in sorted(by.items()):
        candidates=[blend(item) for item in items]
        old=_metrics([(r['probabilities']['V30'],r['outcome']) for r in items])
        new=_metrics([(q,r['outcome']) for r,(q,_) in zip(items,candidates)])
        covered=sum(ok for _,ok in candidates)
        accept=covered>=24 and new['brier']<=old['brier']-.001 and new['log_loss']<old['log_loss'] and new['accuracy']>=old['accuracy']
        choices[key]=accept
        audit.append(dict(city=key[0],lead_minutes=key[1],validation_pairs=len(items),covered=covered,selected=bool(accept),v30=old,candidate=new))
    result=[];applied=0
    for item in final:
        key,r,p=lookup(item)
        if stamp(r['asof'])<selected_at:raise ValueError('INVALID_ANALOGUE_TEST_CUTOFF')
        q=item['probabilities']['V30']
        if choices.get(key[:2],False):
            q,ok=blend(item);applied+=int(ok)
        result.append(dict(item,probabilities=dict(item['probabilities'],**{version:q})))
    return result,dict(train_rows=fit['train_rows'],unique_settlements=fit['unique_settlements'],selected_groups=sum(choices.values()),applied_pairs=applied,groups=audit)
