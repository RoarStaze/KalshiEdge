"""V50: validation-fitted, regularized probability calibration, research only."""
from collections import Counter
from datetime import datetime, timezone
from itertools import product
import math

IDENTITY=dict(slope=1.,offset=0.,floor=0.)
MODELS=('V50A','V50')


def stamp(value):
    t=datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.utcoffset() is None:raise ValueError('NAIVE_CALIBRATION_TIME')
    return t.astimezone(timezone.utc)


def apply(p,params):
    if type(p) not in (int,float) or not math.isfinite(p) or not 0<=p<=1:
        raise ValueError('INVALID_CALIBRATION_PROBABILITY')
    if params==IDENTITY:return p
    q=max(1e-6,min(1-1e-6,p))
    z=params['slope']*math.log(q/(1-q))+params['offset']
    return params['floor']+(1-2*params['floor'])/(1+math.exp(-z))


def fit(rows,cutoff):
    samples=[];seen=set()
    for r in rows:
        t,a,c=(stamp(r[k]) for k in ('target_utc','asof','checked_at'))
        if not a<t<=c<=cutoff:raise ValueError('LATE_OR_INVALID_CALIBRATION_LABEL')
        event=(r['city'],t);lead=r['lead_minutes'];key=(*event,lead)
        if key in seen:raise ValueError('DUPLICATE_CALIBRATION_PAIR')
        seen.add(key)
        if lead not in (5,15,30,45,60) or r['outcome'] not in (0,1):raise ValueError('INVALID_CALIBRATION_ROW')
        p=apply(r['probabilities']['V30'],IDENTITY)
        samples.append((event,lead,p,r['outcome']))
    grid=[dict(slope=s,offset=b,floor=f) for s,b,f in product((.5,.75,1.,1.25,1.5),(-.25,0.,.25),(0.,.01,.025))]
    def choose(data,prior,penalty):
        counts=Counter(x[0] for x in data)
        if len(counts)<48:return prior.copy()
        weighted=[(p,y,1/counts[e]) for e,l,p,y in data]
        def scores(params):
            loss=brier=correct=0.
            for p,y,w in weighted:
                q=apply(p,params);likelihood=q if y else 1-q
                loss-=w*math.log(max(1e-6,likelihood));brier+=w*(q-y)**2
                correct+=w*((q>=.5)==bool(y))
            return loss,brier,correct
        base=scores(prior);best=prior.copy();best_cost=base[0]
        for params in grid:
            ll,br,acc=scores(params)
            cost=ll+penalty*((params['slope']-prior['slope'])**2+(params['offset']-prior['offset'])**2+16*(params['floor']-prior['floor'])**2)
            if cost<best_cost-1e-10 and br<base[1] and acc>=base[2]-1e-10:
                best=params.copy();best_cost=cost
        return best
    global_fit=choose(samples,IDENTITY,8.)
    return dict(short=choose([x for x in samples if x[1]<=15],global_fit,24.),long=choose([x for x in samples if x[1]>15],global_fit,24.),validation_pairs=len(samples),validation_city_hours=len({x[0] for x in samples})) | {'global':global_fit}


def evaluate_calibration(validation,cutoff,final):
    params=fit(validation,cutoff);out=[];applied=0;seen=set()
    for r in final:
        t,a=(stamp(r[k]) for k in ('target_utc','asof'));lead=r['lead_minutes'];key=(r['city'],t,lead)
        if key in seen or not cutoff<=a<t or lead not in (5,15,30,45,60):raise ValueError('INVALID_CALIBRATION_TEST_ROW')
        seen.add(key);p=r['probabilities']['V30'];q=apply(p,params['short' if lead<=15 else 'long']);applied+=int(q!=p)
        out.append(dict(r,probabilities=dict(r['probabilities'],V50A=apply(p,params['global']),V50=q)))
    return out,dict(parameters=params,applied_pairs=applied)
