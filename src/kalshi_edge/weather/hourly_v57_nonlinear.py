"""V57: dense temperature labels with nonlinear atmospheric interactions."""
from collections import defaultdict
from datetime import datetime, timezone
import math
import re
from .hourly_v54_state import ms, finite
from .hourly_v56_dense import _features, fit_dense


def membership(p):
    stations=p.get('station_predictions_f')
    if not isinstance(stations,dict) or len(stations)<2 or any(not isinstance(s,str) or not re.fullmatch(r'K[A-Z0-9]{3}1M',s) for s in stations):return None
    return tuple(sorted(stations))


def interaction_features(x,y):
    # Fixed bounded nonlinear basis: trend/weather, weather/diurnal, curvature.
    a=tuple(max(-4.,min(4.,v)) for v in x)
    b=tuple(max(-4.,min(4.,v)) for v in y[:10])
    return (*a,*b,*(v*v for v in a[2:9]),*(v*v for v in b[:5]),
            *(v*w for v in a[2:8] for w in b[:5]),
            *(v*w for v in a[9:11] for w in (b[0],b[1],b[2],b[3],b[6],b[8])))


class Combined:
    def __init__(self,index,atmosphere,groups,official_membership=None):
        self.index=index;self.atmosphere=atmosphere;self.registry={}
        self.official_membership=official_membership
        evidence=defaultdict(list)
        for g in groups:
            city=g['meta']['city']
            for r,p in g['pairs']:
                m=membership(p)
                a,t=ms(r['asof']),ms(r['target_utc']);cfg=r.get('source_config_version')
                if m is not None and isinstance(cfg,str) and cfg and a<t:evidence[(city,cfg)].append((a,m))
        for key,seq in evidence.items():
            seq.sort();first,m=seq[0]
            conflict=next((a for a,other in seq if other!=m),None)
            self.registry[key]=(first,m,conflict)

    def members(self,city,cfg,a,t=None):
        if self.official_membership is not None:
            return self.official_membership.members(city,cfg,a,t) if t is not None else None
        item=self.registry.get((city,cfg))
        if item is None:return None
        first,m,conflict=item
        return m if first<=a and (conflict is None or a<conflict) else None

    def features(self,history,city,lead,cfg,a,t,e,current):
        x=_features(history,city,lead,cfg,a,t,e,current)
        m=self.members(city,cfg,a,t)
        if x is None or m is None:return None
        r=dict(asof=datetime.fromtimestamp(a/1000,tz=timezone.utc).isoformat(),target_utc=datetime.fromtimestamp(t/1000,tz=timezone.utc).isoformat())
        y=self.atmosphere.features(city,lead,r,{'station_predictions_f':dict.fromkeys(m,0.)})
        return interaction_features(x,y) if y is not None else None


def fit_combined(history,cutoff):
    return fit_dense(history.index,cutoff,feature_fn=history.features,ridge=48.)


def probability(history,city,lead,r,p,fit):
    if fit['status']!='FITTED' or lead not in fit['scales'] or not finite(r.get('strike'),-129,159) or not finite(r.get('current'),-129,159):return None
    a,t,e=(ms(r[k]) for k in ('asof','target_utc','index_event_utc'));cfg=r['source_config_version']
    m=membership(p)
    if m is None or m!=history.members(city,cfg,a,t):return None
    x=history.features(history.index,city,lead,cfg,a,t,e,r['current'])
    if x is None:return None
    delta=max(-8.,min(8.,sum(a*b for a,b in zip(x,fit['beta']))));mu=r['current']+delta
    return .5*math.erfc((r['strike']-mu)/(math.sqrt(2)*fit['scales'][lead]))


def evaluate_combined(history,atmosphere,groups,pool,cutoff,selected_at,validation,final, *, official_membership=None):
    from .hourly_v43_lab import evaluate_lab
    combined=Combined(history,atmosphere,groups,official_membership=official_membership)
    def fitter(_,cutoff):return fit_combined(combined,cutoff)
    def predict(city,lead,r,p,fit,version):return probability(combined,city,lead,r,p,fit)
    return evaluate_lab(groups,pool,cutoff,selected_at,validation,final,fitter=fitter,predictor=predict,models=('V57A',),selected_version='V57')
