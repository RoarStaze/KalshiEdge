"""V51: separate calibration and chronological confidence-policy validation."""
from collections import defaultdict
from .hourly_v50_calibration import apply, fit, stamp, IDENTITY

BASE={'model':'V30','threshold':.90}
THRESHOLDS=(.90,.925,.95,.975)


def ordered(rows,cutoff,*,validation):
    events=defaultdict(list);seen=set()
    for r in rows:
        t,a=(stamp(r[k]) for k in ('target_utc','asof'));l=r['lead_minutes'];key=(r['city'],t,l)
        if key in seen:raise ValueError('DUPLICATE_RISK_PAIR')
        seen.add(key)
        if not a<t or l not in (5,15,30,45,60) or r['outcome'] not in (0,1):raise ValueError('INVALID_RISK_ROW')
        if validation:
            if not t<=stamp(r['checked_at'])<=cutoff:raise ValueError('LATE_RISK_LABEL')
        elif a<cutoff:raise ValueError('INVALID_RISK_TEST_CUTOFF')
        apply(r['probabilities']['V30'],IDENTITY)
        events[key[:2]].append((a,-l,r))
    return [sorted(v,key=lambda x:x[:2]) for _,v in sorted(events.items())]


def score(events,policy,params):
    wins=losses=0
    for sequence in events:
        for _,_,r in sequence:
            p=r['probabilities']['V30'];model=policy['model']
            if model=='V50A':p=apply(p,params['global'])
            elif model=='V50':p=apply(p,params['short' if r['lead_minutes']<=15 else 'long'])
            elif model!='V30':raise ValueError('INVALID_RISK_MODEL')
            if max(p,1-p)>=policy['threshold']:
                if (p>=.5)==bool(r['outcome']):wins+=1
                else:losses+=1
                break
    n=wins+losses;total=len(events)
    return dict(city_hours=total,decisions=n,correct=wins,incorrect=losses,accuracy=wins/n if n else None,coverage=n/total if total else None)


def evaluate_risk_policy(validation,cutoff,final):
    ordered(validation,cutoff,validation=True)
    times=sorted({stamp(r['target_utc']) for r in validation})
    earlier=[];later=[];boundary=None
    if len(times)>=2:
        split=times[min(len(times)-1,max(1,int(.60*len(times))))]
        later=[r for r in validation if stamp(r['target_utc'])>=split]
        boundary=min(stamp(r['asof']) for r in later)
        earlier=[r for r in validation if stamp(r['target_utc'])<split and stamp(r['checked_at'])<=boundary]
    params=fit(earlier,boundary if boundary is not None else cutoff)
    events=ordered(later,cutoff,validation=True)
    baseline=score(events,BASE,params);selected=BASE.copy();best=baseline
    candidates=[]
    for model in ('V50A','V50'):
        for threshold in THRESHOLDS:
            policy=dict(model=model,threshold=threshold);m=score(events,policy,params)
            candidates.append(dict(policy=policy,metrics=m))
            if (params['validation_city_hours']>=48 and baseline['decisions']>=16
                and m['correct']>=baseline['correct'] and m['incorrect']<=baseline['incorrect']
                and (m['correct'],-m['incorrect'])>(best['correct'],-best['incorrect'])):
                selected=policy;best=m
    test=ordered(final,cutoff,validation=False)
    return dict(selected=selected,calibration_city_hours=params['validation_city_hours'],
                calibration_cutoff=boundary.isoformat() if boundary is not None else None,
                parameters=params,validation=dict(V30=baseline,V51=best,candidates=candidates),
                test=dict(V30=score(test,BASE,params),V51=score(test,selected,params)))


def aggregate(folds):
    out={}
    for model in ('V30','V51'):
        m={k:sum(f['test'][model][k] for f in folds) for k in ('city_hours','decisions','correct','incorrect')}
        m['accuracy']=m['correct']/m['decisions'] if m['decisions'] else None
        m['coverage']=m['decisions']/m['city_hours'] if m['city_hours'] else None
        out[model]=m
    return out
