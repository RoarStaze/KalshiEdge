"""Fixed-threshold descriptive confidence audit, not a fitted trading policy."""
from collections import defaultdict
from datetime import datetime, timezone
import math

MODELS=('V14','V24','V30')
THRESHOLDS=(.5,.6,.7,.8,.9,.95)


def confidence_audit(rows):
    events=set(); seen=set(); samples={v:[] for v in MODELS}
    for row in rows:
        t=datetime.fromisoformat(row['target_utc'].replace('Z','+00:00'))
        if t.utcoffset() is None or row['outcome'] not in (0,1):
            raise ValueError('INVALID_CONFIDENCE_ROW')
        event=(row['city'],t.astimezone(timezone.utc))
        pair=(*event,row['lead_minutes'])
        if pair in seen:
            raise ValueError('DUPLICATE_CONFIDENCE_PAIR')
        seen.add(pair); events.add(event)
        for v in MODELS:
            p=row['probabilities'].get(v)
            if type(p) not in (float,int) or not math.isfinite(p) or not 0<=p<=1:
                raise ValueError('INVALID_CONFIDENCE_PROBABILITY')
            samples[v].append((event,max(p,1-p),int((p>=.5)==bool(row['outcome']))))
    n=len(seen)
    result=dict(status='RESEARCH_SCORED' if n else 'INSUFFICIENT_EVIDENCE',
                pairs=n,unique_city_hours=len(events),models={},eligible_for_live_promotion=False)
    if not n:
        return result
    def stats(values):
        count=len(values); correct=sum(y for _,_,y in values); by=defaultdict(list)
        for event,_,y in values:
            by[event].append(y)
        return dict(qualified_pairs=count,correct=correct,coverage=count/n,
                    accuracy=correct/count if count else None,
                    mean_confidence=sum(c for _,c,_ in values)/count if count else None,
                    qualified_city_hours=len(by),
                    balanced_accuracy=sum(sum(y)/len(y) for y in by.values())/len(by) if by else None)
    for v,values in samples.items():
        thresholds={f'{lo:.2f}':stats([s for s in values if s[1]>=lo]) for lo in THRESHOLDS}
        bins=[]; ece=0.
        for i,lo in enumerate(THRESHOLDS):
            hi=THRESHOLDS[i+1] if i+1<len(THRESHOLDS) else 1.
            selected=[s for s in values if s[1]>=lo and (s[1]<hi if hi<1 else s[1]<=hi)]
            m=stats(selected)
            gap=m['mean_confidence']-m['accuracy'] if selected else None
            if selected:
                ece+=len(selected)/n*abs(gap)
            bins.append(dict(lower=lo,upper=hi,pairs=len(selected),mean_confidence=m['mean_confidence'],accuracy=m['accuracy'],gap=gap))
        result['models'][v]=dict(thresholds=thresholds,bins=bins,ece=ece)
    return result
