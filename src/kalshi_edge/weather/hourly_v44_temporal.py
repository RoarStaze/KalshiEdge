"""V44: causal recent-error correction with fixed two- and six-hour half-lives."""
from bisect import bisect_left, bisect_right
from collections import defaultdict, Counter
from datetime import datetime, timezone, timedelta
from statistics import NormalDist
import math

MODELS={'V44A':2.,'V44B':6.}
NORMAL=NormalDist()


def stamp(value):
    t=datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.utcoffset() is None:raise ValueError('NAIVE_TEMPORAL_TIME')
    return t.astimezone(timezone.utc)


def finite(v,lo,hi):
    return type(v) in (int,float) and math.isfinite(v) and lo<=v<=hi


def clip(v,lo,hi):return max(lo,min(hi,v))


class History:
    def __init__(self,groups):
        self.rows={};buckets=defaultdict(list)
        for g in groups:
            city,lead=g['meta']['city'],g['meta']['lead_minutes']
            for r,_ in g['pairs']:
                t,a,c=(stamp(r[k]) for k in ('target_utc','asof','checked_at'))
                if not a<t<=c:raise ValueError('INVALID_TEMPORAL_CHRONOLOGY')
                key=(city,lead,t)
                if key in self.rows:raise ValueError('DUPLICATE_TEMPORAL_ROW')
                self.rows[key]=r
                if finite(r.get('actual'),-129,159) and finite(r.get('mean'),-129,159):
                    buckets[(city,lead,r['source_config_version'])].append((t,c,clip(r['actual']-r['mean'],-4.,4.)))
        self.buckets={}
        for key,values in buckets.items():
            values.sort();self.buckets[key]=([v[0] for v in values],values)

    def bias(self,city,lead,row,half_life):
        asof,target=stamp(row['asof']),stamp(row['target_utc'])
        times,values=self.buckets.get((city,lead,row['source_config_version']),([],[]))
        lo=bisect_left(times,asof-timedelta(hours=12));hi=bisect_right(times,asof)
        samples=[(t,e) for t,c,e in values[lo:hi] if t<target and c<=asof]
        if len(samples)<3:return None
        weights=[2**(-(asof-t).total_seconds()/3600/half_life) for t,e in samples]
        if sum(weights)<1:return None
        return clip(sum(w*e for w,(_,e) in zip(weights,samples))/(sum(weights)+2.),-3.,3.)


def corrected(history,city,lead,row,base,half_life):
    if half_life not in MODELS.values():raise ValueError('INVALID_HALF_LIFE')
    if not finite(base,0,1) or not finite(row.get('sigma'),.001,30):raise ValueError('INVALID_TEMPORAL_FORECAST')
    bias=history.bias(city,lead,row,half_life)
    if bias is None:return None
    if bias==0:return base
    # Shift the equivalent Gaussian latent probability; retain half of V30.
    z=NORMAL.inv_cdf(clip(base,1e-6,1-1e-6))
    candidate=NORMAL.cdf(z+clip(bias/max(.4,row['sigma']),-2.,2.))
    return .5*base+.5*candidate


def metrics(rows):
    n=len(rows)
    return dict(brier=sum((p-y)**2 for p,y in rows)/n,
                log_loss=-sum(math.log(clip(p if y else 1-p,1e-6,1-1e-6)) for p,y in rows)/n,
                accuracy=sum((p>=.5)==bool(y) for p,y in rows)/n)


def evaluate_temporal(groups,cutoff,validation,final, *, history_type=History, models=MODELS, selected_version="V44"):
    history=history_type(groups);by=defaultdict(list);seen=set()
    def lookup(item):
        key=(item['city'],item['lead_minutes'],stamp(item['target_utc']))
        return key,history.rows[key]
    def predict(item,version):
        key,r=lookup(item);base=item['probabilities']['V30']
        q=corrected(history,key[0],key[1],r,base,models[version])
        return (base if q is None else q),q is not None
    for item in validation:
        key,r=lookup(item)
        if key in seen or stamp(r['checked_at'])>cutoff or r['outcome']!=item['outcome']:
            raise ValueError('INVALID_TEMPORAL_VALIDATION')
        seen.add(key);by[key[:2]].append(item)
    choices={};accepted={};audit=[]
    for key,items in sorted(by.items()):
        old=metrics([(r['probabilities']['V30'],r['outcome']) for r in items]);candidates={}
        for version in models:
            preds=[predict(r,version) for r in items]
            covered=sum(ok for _,ok in preds)
            m=metrics([(q,r['outcome']) for r,(q,_) in zip(items,preds)])
            ok=covered>=24 and m['brier']<=old['brier']-.001 and m['log_loss']<old['log_loss'] and m['accuracy']>=old['accuracy']
            candidates[version]=dict(metrics=m,covered=covered,accepted=ok)
        passing=[v for v in models if candidates[v]['accepted']];accepted[key]=set(passing)
        choice=min(passing,key=lambda v:(candidates[v]['metrics']['brier'],candidates[v]['metrics']['log_loss'],v),default='V30')
        choices[key]=choice;audit.append(dict(city=key[0],lead_minutes=key[1],selected=choice,validation_pairs=len(items),v30=old,candidates=candidates))
    result=[];applied=Counter();seen=set()
    for item in final:
        key,r=lookup(item)
        if key in seen or stamp(r['asof'])<cutoff:raise ValueError('INVALID_TEMPORAL_TEST_CUTOFF')
        seen.add(key);base=item['probabilities']['V30'];probs=dict(item['probabilities']);used={}
        for v in models:
            q,ok=predict(item,v) if v in accepted.get(key[:2],()) else (base,False)
            probs[v]=q;used[v]=ok;applied[v]+=int(ok)
        choice=choices.get(key[:2],'V30');probs[selected_version]=probs[choice];applied[selected_version]+=int(used.get(choice,False))
        result.append(dict(item,probabilities=probs))
    return result,dict(selected_groups=sum(v!='V30' for v in choices.values()),applied_pairs={v:applied[v] for v in (*models,selected_version)},groups=audit)
