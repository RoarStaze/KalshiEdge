"""V54: local linear state-space filter on full cached minute-index trajectories."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime
import math

MODELS={'V54A':2.,'V54B':8.}


def ms(value):
    t=datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.utcoffset() is None:raise ValueError('NAIVE_STATE_TIME')
    return int(t.timestamp()*1000)


def finite(v,lo,hi):
    return type(v) in (int,float) and math.isfinite(v) and lo<=v<=hi


class History:
    def __init__(self,cities):
        self.points={}
        for city,rows in cities.items():
            events={};groups=defaultdict(list)
            for r in rows:
                t,a,v,c=(r[k] for k in ('event_ms','available_ms','temp_f','config_version'))
                if type(t) is not int or type(a) is not int or a<t or not finite(v,-129,159) or not isinstance(c,str) or not c:raise ValueError('INVALID_STATE_POINT')
                if t in events:
                    if events[t]!=r:raise ValueError('CONFLICTING_STATE_POINT')
                    continue
                events[t]=r
                if r['status']=='normal':groups[c].append((t,a,v))
            for c,seq in groups.items():
                seq.sort();self.points[(city,c)]=([x[0] for x in seq],seq)

    def window(self,city,row):
        a,t,e=(ms(row[k]) for k in ('asof','target_utc','index_event_utc'))
        if not e<=a<t or a-e>20*60000 or t-e>90*60000:return None
        times,seq=self.points.get((city,row['source_config_version']),([],[]))
        lo=bisect_left(times,e-90*60000);hi=bisect_right(times,e)
        points=[(s,v) for s,available,v in seq[lo:hi] if available<=a]
        if len(points)<15 or points[-1][0]!=e or abs(points[-1][1]-row['current'])>1e-6:return None
        if points[-1][0]-points[0][0]<20*60000 or any(y[0]-x[0]>10*60000 for x,y in zip(points,points[1:])):return None
        return points,(t-e)/3600000


def probability(history,city,row,version):
    q=MODELS[version]
    if not finite(row.get('current'),-129,159) or not finite(row.get('sigma'),.001,30) or not finite(row.get('strike'),-129,159):return None
    window=history.window(city,row)
    if window is None:return None
    points,h=window
    # State is temperature and hourly tendency. White acceleration process;
    # covariance follows the irregular minute spacing, not the number of rows.
    temp=points[0][1];velocity=0.;p00=.25;p01=0.;p11=16.;noise=.15**2
    previous=points[0][0];innovation_var=0.
    for t,value in points[1:]:
        dt=(t-previous)/3600000;previous=t
        temp+=dt*velocity
        p00,p01,p11=(p00+2*dt*p01+dt*dt*p11+q*dt**3/3,p01+dt*p11+q*dt*dt/2,p11+q*dt)
        error=value-temp;s=p00+noise;k0=p00/s;k1=p01/s
        temp+=k0*error;velocity+=k1*error
        p00,p01,p11=(p00*(1-k0),p01*(1-k0),max(0.,p11-k1*p01))
        innovation_var=.9*innovation_var+.1*min(error*error,9.)
    d=-math.expm1(-h)
    mean=row['current']+max(-5.,min(5.,velocity))*d
    variance=max(.05**2,.5*row['sigma']**2,p00+2*d*p01+d*d*p11+q*h**3/3+innovation_var)
    return .5*math.erfc((row['strike']-mean)/math.sqrt(2*variance))


def evaluate_state(history,groups,pool,cutoff,selected_at,validation,final):
    from .hourly_v43_lab import evaluate_lab
    def fitter(_,cutoff):return dict(train_rows=0,unique_settlements=0)
    def predict(city,lead,r,p,fit,version):return probability(history,city,r,version)
    return evaluate_lab(groups,pool,cutoff,selected_at,validation,final,fitter=fitter,
                        predictor=predict,models=tuple(MODELS),selected_version='V54')
