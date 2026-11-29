"""V47: fixed robust trajectories from already available cached index anchors."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import timedelta
from statistics import median
import math
from .hourly_v43_lab import stamp, finite, clip, evaluate_lab

MODELS={'V47A':30,'V47B':60}


def anchor(row):
    try:
        e,a,t=(stamp(row[k]) for k in ('index_event_utc','asof','target_utc'))
        cfg=row['source_config_version'];cur=row['current']
    except (KeyError,TypeError,ValueError,AttributeError):return None
    if not (e<=a<t and a-e<=timedelta(minutes=20) and isinstance(cfg,str) and cfg and finite(cur,-129,159)):
        return None
    return e,a,t,cfg,cur


class Trajectory:
    def __init__(self,groups):
        points=defaultdict(lambda:defaultdict(set))
        for g in groups:
            city=g['meta']['city']
            for r,_ in g['pairs']:
                v=anchor(r)
                if v is None:continue
                e,a,_,cfg,cur=v
                points[(city,cfg)][e].add((a,cur))
        self.points={k:(sorted(v),v) for k,v in points.items()}

    def slope(self,city,row,minutes):
        v=anchor(row)
        if v is None:return None
        e,a,_,cfg,cur=v
        times,points=self.points.get((city,cfg),([],{}))
        lo=bisect_left(times,e-timedelta(minutes=minutes));hi=bisect_right(times,e-timedelta(minutes=8))
        slopes=[]
        for prior in times[lo:hi]:
            known={value for receipt,value in points[prior] if receipt<=a}
            if len(known)!=1:continue
            slopes.append((cur-next(iter(known)))*3600/(e-prior).total_seconds())
        if len(slopes)<2:return None
        return clip(median(slopes),-5.,5.)


def evaluate_trajectory(groups,pool,cutoff,selected_at,validation,final):
    history=Trajectory(groups)
    def fitter(_,cutoff):
        # Fixed estimator; no settlement labels are fitted.
        return dict(train_rows=0,unique_settlements=0)
    def predict(city,lead,r,p,fit,version):
        v=anchor(r)
        if v is None or not finite(r.get('sigma'),.001,30) or not finite(r.get('strike'),-129,159):return None
        slope=history.slope(city,r,MODELS[version])
        if slope is None:return None
        e,a,t,cfg,cur=v
        hours=(t-e).total_seconds()/3600
        if not 0<hours<=1.5:return None
        # Dampen extrapolation towards persistence rather than assuming constant slope.
        mean=clip(cur+slope*(1-math.exp(-hours)),-129.,159.)
        return .5*math.erfc((r['strike']-mean)/(math.sqrt(2)*max(.05,r['sigma'])))
    return evaluate_lab(groups,pool,cutoff,selected_at,validation,final,fitter=fitter,
                        predictor=predict,models=tuple(MODELS),selected_version='V47')
