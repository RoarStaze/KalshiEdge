"""V42: validation-selected agreement gates, not probability recalibration."""
from collections import defaultdict
from datetime import datetime, timezone
import math

POLICIES=('V30_ONLY','CONSENSUS_CONFIRM','CONSENSUS_EXPAND')


def stamp(value):
    t=datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.utcoffset() is None:raise ValueError('NAIVE_DECISION_TIME')
    return t.astimezone(timezone.utc)


def qualifies(row,policy):
    p,q=(row['probabilities'][k] for k in ('V30','V24'))
    if any(type(v) not in (float,int) or not math.isfinite(v) or not 0<=v<=1 for v in (p,q)):
        raise ValueError('INVALID_DECISION_PROBABILITY')
    a,b=max(p,1-p),max(q,1-q)
    if policy=='V30_ONLY':return a>=.90
    agreement=(p>=.5)==(q>=.5)
    confirm=agreement and a>=.90 and b>=.80
    if policy=='CONSENSUS_CONFIRM':return confirm
    if policy=='CONSENSUS_EXPAND':return confirm or (agreement and a>=.85 and b>=.90)
    raise ValueError('UNKNOWN_DECISION_POLICY')


def evaluate(rows,policy,supported_groups):
    groups={tuple(g) for g in supported_groups}; events=defaultdict(list);seen=set()
    for r in rows:
        target,asof=stamp(r['target_utc']),stamp(r['asof'])
        key=(r['city'],target);lead=r['lead_minutes'];pair=(*key,lead)
        if pair in seen:raise ValueError('DUPLICATE_DECISION_PAIR')
        seen.add(pair)
        if not asof<target or r['outcome'] not in (0,1) or lead not in (5,15,30,45,60):raise ValueError('INVALID_DECISION_ROW')
        rule=policy if (r['city'],lead) in groups else 'V30_ONLY'
        if qualifies(r,rule):events[key].append((asof,-lead,r))
        else:events[key]
    correct=decisions=0
    for candidates in events.values():
        if candidates:
            _,_,r=min(candidates,key=lambda x:x[:2]);decisions+=1
            correct+=int((r['probabilities']['V30']>=.5)==bool(r['outcome']))
    n=len(events)
    return dict(available_city_hours=n,decisions=decisions,correct=correct,incorrect=decisions-correct,
                coverage=decisions/n if n else None,accuracy=correct/decisions if decisions else None)


def select_policy(validation,cutoff):
    for r in validation:
        if not stamp(r['asof'])<stamp(r['target_utc'])<=stamp(r['checked_at'])<=cutoff:
            raise ValueError('LATE_VALIDATION_LABEL')
    counts=defaultdict(set)
    for r in validation:counts[(r['city'],r['lead_minutes'])].add(stamp(r['target_utc']))
    supported=[list(k) for k,v in sorted(counts.items()) if len(v)>=24]
    metrics={p:evaluate(validation,p,supported) for p in POLICIES};base=metrics['V30_ONLY']
    selected='V30_ONLY'
    if base['decisions']>=24:
        eligible=[p for p in POLICIES[1:] if metrics[p]['decisions']>=24
                  and metrics[p]['correct']>=base['correct'] and metrics[p]['incorrect']<=base['incorrect']
                  and (metrics[p]['correct']>base['correct'] or metrics[p]['incorrect']<base['incorrect'])]
        if eligible:selected=max(eligible,key=lambda p:(metrics[p]['accuracy'],metrics[p]['correct']))
    return dict(selected=selected,supported_groups=supported,validation=metrics)


def aggregate(folds):
    result={}
    for key in ('V30_ONLY','V42'):
        m={k:sum(f[key][k] for f in folds) for k in ('available_city_hours','decisions','correct','incorrect')}
        m['accuracy']=m['correct']/m['decisions'] if m['decisions'] else None
        m['coverage']=m['decisions']/m['available_city_hours'] if m['available_city_hours'] else None
        result[key]=m
    return result
