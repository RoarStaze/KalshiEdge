"""Fixed earliest-qualification policy, one decision per cached city-hour."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import math

MODELS=('V14','V24','V30')
THRESHOLDS=(.5,.7,.8,.9,.95)


def stamp(value):
    t=datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.utcoffset() is None:
        raise ValueError('INVALID_DECISION_CHRONOLOGY')
    return t.astimezone(timezone.utc)


def decision_audit(rows, *, models=MODELS):
    events=defaultdict(list); seen=set()
    for r in rows:
        target=stamp(r['target_utc']); asof=stamp(r['asof'])
        if asof>=target:
            raise ValueError('INVALID_DECISION_CHRONOLOGY')
        key=(r['city'],target); lead=r['lead_minutes']; pair=(*key,lead)
        if pair in seen:
            raise ValueError('DUPLICATE_DECISION_PAIR')
        seen.add(pair)
        if lead not in (5,15,30,45,60) or r['outcome'] not in (0,1):
            raise ValueError('INVALID_DECISION_ROW')
        for v in models:
            p=r['probabilities'].get(v)
            if type(p) not in (int,float) or not math.isfinite(p) or not 0<=p<=1:
                raise ValueError('INVALID_DECISION_PROBABILITY')
        events[key].append((asof,-lead,r))
    ordered=[sorted(events[key],key=lambda x:(x[0],x[1])) for key in sorted(events)]
    n=len(ordered)
    result=dict(status='RESEARCH_SCORED' if n else 'INSUFFICIENT_EVIDENCE',
                available_pairs=len(seen),available_city_hours=n,models={},
                eligible_for_live_promotion=False,real_orders_enabled=False)
    if not n:
        return result
    for v in models:
        thresholds={}
        for threshold in THRESHOLDS:
            chosen=[]
            for sequence in ordered:
                for _,_,r in sequence:
                    p=r['probabilities'][v]; confidence=max(p,1-p)
                    if confidence>=threshold:
                        chosen.append((r,confidence,int((p>=.5)==bool(r['outcome']))))
                        break
            count=len(chosen); correct=sum(y for _,_,y in chosen)
            by_lead=Counter(str(r['lead_minutes']) for r,_,_ in chosen)
            thresholds[f'{threshold:.2f}']=dict(decisions=count,correct=correct,
                incorrect=count-correct,coverage=count/n,accuracy=correct/count if count else None,
                mean_confidence=sum(c for _,c,_ in chosen)/count if count else None,
                by_lead=dict(sorted(by_lead.items())))
        result['models'][v]=thresholds
    return result
