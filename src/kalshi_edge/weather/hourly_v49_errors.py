"""V49: descriptive paired failure analysis; never a model selection rule."""
from collections import defaultdict
from datetime import datetime, timezone
import math


def stamp(value):
    t=datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.utcoffset() is None:raise ValueError('NAIVE_AUDIT_TIME')
    return t.astimezone(timezone.utc)


def block_interval(events):
    """Resample UTC dates jointly across cities, keeping horizons together."""
    import numpy as np
    blocks=defaultdict(list)
    for (_,t),values in events.items():blocks[t.date()].append(sum(values)/len(values))
    n=len(blocks)
    result=dict(blocks=n,interval=None,method='UTC_DAY_BLOCK_BOOTSTRAP_DESCRIPTIVE')
    if n<8:return result
    sums=np.asarray([sum(blocks[k]) for k in sorted(blocks)])
    sizes=np.asarray([len(blocks[k]) for k in sorted(blocks)])
    rng=np.random.default_rng(49);idx=rng.integers(0,n,size=(2000,n))
    draws=sums[idx].sum(axis=1)/sizes[idx].sum(axis=1)
    result['interval']=[float(x) for x in np.quantile(draws,[.025,.975])]
    return result


def audit(rows, *, models=('V24','V30','V43A','V44','V48')):
    events=defaultdict(list);seen=set();groups=defaultdict(list)
    if 'V30' not in models:raise ValueError('MISSING_INCUMBENT')
    for r in rows:
        t,a=stamp(r['target_utc']),stamp(r['asof']);lead=r['lead_minutes'];key=(r['city'],t)
        pair=(*key,lead)
        if pair in seen:raise ValueError('DUPLICATE_ERROR_PAIR')
        seen.add(pair)
        if not a<t or lead not in (5,15,30,45,60):raise ValueError('INVALID_ERROR_CHRONOLOGY')
        if any(type(r[k]) not in (float,int) or not math.isfinite(r[k]) for k in ('strike','actual','current')) or r['outcome']!=int(r['actual']>=r['strike']):raise ValueError('INVALID_ERROR_LABEL')
        for m in models:
            p=r['probabilities'][m]
            if type(p) not in (float,int) or not math.isfinite(p) or not 0<=p<=1:raise ValueError('INVALID_ERROR_PROBABILITY')
        events[key].append((a,-lead,r));groups[(r['city'],lead)].append(r)
    for seq in events.values():seq.sort(key=lambda x:x[:2])
    def correct(r,m):return int((r['probabilities'][m]>=.5)==bool(r['outcome']))
    def loss(r,m):return (r['probabilities'][m]-r['outcome'])**2
    out=dict(status='DESCRIPTIVE_ONLY',pairs=len(rows),city_hours=len(events),models={},eligible_for_live_promotion=False)
    for m in models:
        selected=[]
        for key in sorted(events):
            for _,_,r in events[key]:
                p=r['probabilities'][m]
                if max(p,1-p)>=.9:
                    selected.append(r);break
        wrong=[r for r in selected if not correct(r,m)]
        misses=[dict(city=r['city'],lead_minutes=r['lead_minutes'],target_utc=r['target_utc'],asof=r['asof'],strike=r['strike'],actual=r['actual'],current=r['current'],probability_yes=r['probabilities'][m],outcome=r['outcome']) for r in wrong]
        delta={key:[loss(r,m)-loss(r,'V30') for _,_,r in seq] for key,seq in events.items()}
        out['models'][m]=dict(qualified=dict(decisions=len(selected),correct=len(selected)-len(wrong),incorrect=len(wrong)),mistakes=misses,
            paired=dict(rescued=sum(correct(r,m)>correct(r,'V30') for r in rows),harmed=sum(correct(r,m)<correct(r,'V30') for r in rows),
                        balanced_brier_delta=sum(sum(v)/len(v) for v in delta.values())/len(delta) if delta else None,day_block_brier_delta=block_interval(delta)),
            groups=[dict(city=c,lead_minutes=l,pairs=len(v),incorrect=sum(1-correct(r,m) for r in v),accuracy=sum(correct(r,m) for r in v)/len(v),brier=sum(loss(r,m) for r in v)/len(v),brier_delta=sum(loss(r,m)-loss(r,'V30') for r in v)/len(v)) for (c,l),v in sorted(groups.items())])
    return out
