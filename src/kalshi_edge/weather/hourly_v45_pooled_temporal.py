"""V45: causal cross-horizon bias with one weight per city-hour."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import timedelta
from .hourly_v44_temporal import History, stamp, clip, evaluate_temporal

MODELS={'V45A':2.,'V45B':6.}


class PooledHistory(History):
    def __init__(self,groups):
        super().__init__(groups)
        combined=defaultdict(lambda:defaultdict(list))
        for (city,lead,cfg),(_,values) in self.buckets.items():
            for target,checked,error in values:
                combined[(city,cfg)][target].append((lead,checked,error))
        self.pooled={key:(sorted(events),events) for key,events in combined.items()}

    def bias(self,city,lead,row,half_life):
        asof,target=stamp(row['asof']),stamp(row['target_utc'])
        times,events=self.pooled.get((city,row['source_config_version']),([],{}))
        lo=bisect_left(times,asof-timedelta(hours=12));hi=bisect_right(times,asof)
        samples=[]
        for t in times[lo:hi]:
            if t>=target:continue
            # Normalize horizon similarity within each event before applying
            # time decay. Repeated forecasts cannot amplify event weight.
            usable=[(2**(-abs(lead-other)/30),error) for other,checked,error in events[t] if checked<=asof]
            if not usable:continue
            e=sum(w*v for w,v in usable)/sum(w for w,_ in usable)
            samples.append((2**(-(asof-t).total_seconds()/3600/half_life),e))
        mass=sum(w for w,_ in samples)
        if len(samples)<3 or mass<1:return None
        return clip(sum(w*e for w,e in samples)/(mass+2.),-3.,3.)


def evaluate_pooled(groups,cutoff,validation,final):
    return evaluate_temporal(groups,cutoff,validation,final,history_type=PooledHistory,
                             models=MODELS,selected_version='V45')
