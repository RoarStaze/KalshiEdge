"""V43: two low-cost, physically anchored residual-distribution challengers."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import math

CITIES=('chicago','nyc','la-coastal','miami')
LEADS=(5,15,30,45,60)
MODELS=('V43A','V43B')


def stamp(value):
    t=datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.utcoffset() is None:raise ValueError('NAIVE_LAB_TIME')
    return t.astimezone(timezone.utc)


def finite(v,lo,hi):
    return type(v) in (int,float) and math.isfinite(v) and lo<=v<=hi


def clip(v,lo,hi):
    return max(lo,min(hi,v))


def inputs(city,lead,row,pred,version):
    cur,mean,sigma=(row.get(k) for k in ('current','mean','sigma'))
    lamp,obs,physical=(pred.get(k) for k in ('v21_delta_f','v23_obs_delta_f','mean_f'))
    if city not in CITIES or lead not in LEADS or not (finite(cur,-129,159) and finite(mean,-129,159)
            and finite(sigma,.001,30) and finite(lamp,-10,10) and finite(physical,-129,159)):
        return None
    if obs is not None and not finite(obs,-10,10):return None
    trend=mean-cur;h=(lead-30)/30;hour=stamp(row['target_utc']).hour
    denom=1. if version=='V43A' else max(.4,sigma)
    x=[clip(v/denom,-6.,6.) for v in (trend,lamp-trend,0. if obs is None else obs-trend,physical-mean)]
    disagreement=(abs(lamp-trend)+(0. if obs is None else abs(obs-trend)))/max(.4,sigma)
    bucket=f'{int(lead<=15)}:{int(disagreement>=1.5)}:{int(obs is None)}'
    return (1.,*x,float(obs is None),h,*(h*v for v in x[:3]),
            math.sin(math.tau*hour/24),math.cos(math.tau*hour/24),
            clip((cur-50)/25,-4.,4.),*(float(city==c) for c in CITIES)),bucket


def fit_lab(pool,cutoff):
    import numpy as np
    samples=[];seen=set()
    for city,lead,r,p in pool:
        target,checked=stamp(r['target_utc']),stamp(r['checked_at'])
        if not stamp(r['asof'])<target<=checked:raise ValueError('INVALID_LAB_CHRONOLOGY')
        if checked>cutoff:continue
        event=(city,target);key=(*event,lead)
        if key in seen:raise ValueError('DUPLICATE_LAB_DONOR')
        seen.add(key)
        if not finite(r.get('actual'),-129,159):continue
        a=inputs(city,lead,r,p,'V43A');b=inputs(city,lead,r,p,'V43B')
        if a is not None and b is not None:samples.append((event,a[0],b[0],b[1],r['actual']-r['mean'],r['sigma']))
    counts=Counter(s[0] for s in samples)
    result=dict(train_rows=len(samples),unique_settlements=len(counts),cutoff=cutoff.isoformat())
    if len(counts)<48:return dict(result,status='INSUFFICIENT_EVIDENCE')
    w=np.asarray([1/counts[s[0]] for s in samples]);sigma=np.asarray([s[5] for s in samples]);raw=np.asarray([s[4] for s in samples])
    models={}
    for version,column in zip(MODELS,(1,2)):
        X=np.asarray([s[column] for s in samples]);y=np.clip(raw if version=='V43A' else raw/sigma,-6.,6.)
        robust=np.ones(len(y));penalty=np.eye(X.shape[1])*8.
        for _ in range(3):
            wt=w*robust;beta=np.linalg.solve(X.T@(wt[:,None]*X)+penalty,X.T@(wt*y))
            errors=y-X@beta;robust=np.minimum(1.,1.5/np.maximum(abs(errors),1e-9))
        residual=np.clip((raw-X@beta)/sigma if version=='V43A' else raw/sigma-X@beta,-6.,6.)
        global_var=clip((float(w@(residual**2))+48)/(float(w.sum())+48),.25,4.)
        scales={}
        if version=='V43B':
            buckets=defaultdict(lambda:[0.,0.])
            for s,weight,error in zip(samples,w,residual):
                item=buckets[s[3]];item[0]+=float(weight);item[1]+=float(weight*error**2)
            scales={k:math.sqrt(clip((total+32*global_var)/(mass+32),.25,4.)) for k,(mass,total) in buckets.items() if mass>=12}
        models[version]=dict(beta=beta.tolist(),global_scale=math.sqrt(global_var),scales=scales)
    return dict(result,status='FITTED',models=models)


def probability(city,lead,row,pred,fit,version):
    if version not in MODELS:raise ValueError('UNKNOWN_LAB_MODEL')
    if fit.get('status')!='FITTED' or not finite(row.get('strike'),-129,159):return None
    feature=inputs(city,lead,row,pred,version)
    if feature is None:return None
    x,bucket=feature;m=fit['models'][version]
    delta=sum(a*b for a,b in zip(x,m['beta']))*(1. if version=='V43A' else row['sigma'])
    mean=clip(row['mean']+clip(delta,-6.,6.),-129,159)
    sigma=max(.05,row['sigma']*m['scales'].get(bucket,m['global_scale']))
    return .5*math.erfc((row['strike']-mean)/(math.sqrt(2)*sigma))


def metrics(rows):
    n=len(rows)
    if not n:return None
    return dict(brier=sum((p-y)**2 for p,y in rows)/n,
                log_loss=sum(-math.log(clip(p if y else 1-p,1e-6,1-1e-6)) for p,y in rows)/n,
                accuracy=sum((p>=.5)==bool(y) for p,y in rows)/n)


def evaluate_lab(groups,pool,cutoff,selected_at,validation,final, *, fitter=fit_lab, predictor=probability, models=MODELS, selected_version="V43"):
    fit=fitter(pool,cutoff);index={}
    for g in groups:
        for r,p in g['pairs']:
            key=(g['meta']['city'],g['meta']['lead_minutes'],stamp(r['target_utc']))
            if key in index:raise ValueError('DUPLICATE_LAB_ROW')
            index[key]=(r,p)
    def lookup(item):
        key=(item['city'],item['lead_minutes'],stamp(item['target_utc']))
        r,p=index[key];return key,r,p
    def blend(item,version):
        key,r,p=lookup(item);base=item['probabilities']['V30']
        q=predictor(key[0],key[1],r,p,fit,version)
        return (base if q is None else .5*base+.5*q),q is not None
    by=defaultdict(list);seen=set()
    for item in validation:
        key,r,p=lookup(item)
        if key in seen or not cutoff<=stamp(r['asof'])<stamp(r['target_utc'])<=stamp(r['checked_at'])<=selected_at or item['outcome']!=r['outcome']:
            raise ValueError('INVALID_LAB_VALIDATION')
        seen.add(key);by[key[:2]].append(item)
    choices={};audit=[];accepted={}
    for key,items in sorted(by.items()):
        old=metrics([(r['probabilities']['V30'],r['outcome']) for r in items]);candidates={}
        for version in models:
            preds=[blend(r,version) for r in items]
            m=metrics([(q,r['outcome']) for r,(q,_) in zip(items,preds)])
            covered=sum(ok for _,ok in preds)
            ok=covered>=24 and m['brier']<=old['brier']-.001 and m['log_loss']<old['log_loss'] and m['accuracy']>=old['accuracy']
            candidates[version]=dict(metrics=m,covered=covered,accepted=ok)
        passing=[v for v in models if candidates[v]['accepted']]
        accepted[key]=set(passing)
        choice=min(passing,key=lambda v:(candidates[v]['metrics']['brier'],candidates[v]['metrics']['log_loss'],v),default='V30')
        choices[key]=choice;audit.append(dict(city=key[0],lead_minutes=key[1],validation_pairs=len(items),v30=old,candidates=candidates,selected=choice))
    result=[];applied=Counter();seen=set()
    for item in final:
        key,r,p=lookup(item)
        if key in seen or stamp(r['asof'])<selected_at:raise ValueError('INVALID_LAB_TEST_CUTOFF')
        seen.add(key);base=item['probabilities']['V30'];probs=dict(item['probabilities']);available={}
        for version in models:
            q,ok=blend(item,version) if version in accepted.get(key[:2],()) else (base,False)
            probs[version]=q;available[version]=ok;applied[version]+=int(ok)
        choice=choices.get(key[:2],'V30');probs[selected_version]=probs[choice];applied[selected_version]+=int(available.get(choice,False))
        result.append(dict(item,probabilities=probs))
    return result,dict(train_rows=fit['train_rows'],unique_settlements=fit['unique_settlements'],selected_groups=sum(v!='V30' for v in choices.values()),applied_pairs={v:applied[v] for v in (*models,selected_version)},groups=audit)
