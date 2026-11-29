"""Freeze the final V29/V30 fold for standalone, research-only inference."""
from pathlib import Path
from datetime import timedelta
import argparse
import hashlib
import json
import math
import re
import os
import tempfile

from .hourly_v21_tendency import tendency_forecast
from .hourly_v23_fast import forecast_fast, canonical, read_pairs
from .hourly_v24_residual import forecast_residual, predict_residual
from .hourly_v25_distribution import calibrated_forecast
from .hourly_v26_pooled import forecast_pooled
from .hourly_v27_nonlinear import forecast_nonlinear
from .hourly_v28_direct import forecast_direct
from .hourly_v29_walkforward import VERSIONS, WINDOWS, stamp, summarize
from .hourly_v30_coverage import complete_rows

SCHEMA='V33_FROZEN_V30_RESEARCH_V1'
STAGES=('v20_regime','v21_tendency','v23_fast','v24_residual','v25_distribution',
        'v26_pooled','v27_nonlinear','v28_direct','v30_validation_policy')


def extract_policy(report, cutoff):
    if report['status']!='RESEARCH_SCORED':
        raise ValueError('POLICY_UNSCORED')
    return dict(kind='V30_CHAIN',selection_cutoff=cutoff,selected_weight=report['selected_weight'],
                stages={k:{f:report[k][f] for f in ('selected','fit','fitted_weight') if f in report[k]}
                        for k in STAGES})


def predict_policy(city,lead,row,pred,policy):
    if not stamp(policy['selection_cutoff'])<=stamp(row['asof'])<stamp(row['target_utc']):
        raise ValueError('POLICY_CUTOFF_OR_CHRONOLOGY')
    # Explicit whitelist: settlement and later labels are never inference inputs.
    r={k:row[k] for k in ('current','mean','sigma','p','strike','target_utc','asof')}
    if not all(type(r[k]) in (int,float) and math.isfinite(r[k]) for k in ('current','mean','sigma','p','strike')) or not (0<r['sigma']<=30 and 0<=r['p']<=1):
        raise ValueError('INVALID_POLICY_INPUT')
    kind=policy['kind']
    if kind=='V14':
        return r['p']
    if kind=='POOLED_RIDGE':
        return forecast_pooled(city,lead,r,pred,r,policy['fit'])['p']
    if kind!='V30_CHAIN':
        raise ValueError('UNKNOWN_POLICY_KIND')
    stages=policy['stages']
    def selected(k,name):return stages[k]['selected']==name
    def fit(k):return stages[k]['fit']
    w=policy['selected_weight']
    if selected('v20_regime','REGIME'):
        from .hourly_v20_regime import weight_for
        w=weight_for(r,pred,fit('v20_regime'))
    mu=(1-w)*r['mean']+w*pred['mean_f']
    variance=(1-w)*(r['sigma']**2+(r['mean']-mu)**2)+w*(pred['sigma_f']**2+(pred['mean_f']-mu)**2)
    base=dict(r,mean=mu,sigma=math.sqrt(variance),p=(1-w)*r['p']+w*.5*math.erfc((r['strike']-pred['mean_f'])/(math.sqrt(2)*pred['sigma_f'])))
    if selected('v21_tendency','TENDENCY') and pred.get('v21_delta_f') is not None:
        base=tendency_forecast(r,pred,stages['v21_tendency']['fitted_weight'])
    if selected('v23_fast','ASOS_LAMP'):
        base=forecast_fast(r,pred,base,fit('v23_fast'))
    if selected('v24_residual','ROBUST_RIDGE'):
        base=forecast_residual(r,pred,base,fit('v24_residual'))
    v24=base['p']
    if not selected('v30_validation_policy','V24_V28_EQUAL_BLEND'):
        return v24
    if selected('v25_distribution','EMPIRICAL_ERRORS'):
        base=calibrated_forecast(r,predict_residual(r,pred,fit('v24_residual')),base,fit('v25_distribution'))
    if selected('v26_pooled','POOLED_RIDGE'):
        base=forecast_pooled(city,lead,r,pred,base,fit('v26_pooled'))
    if selected('v27_nonlinear','NONLINEAR_RIDGE'):
        base=forecast_nonlinear(city,lead,r,pred,base,fit('v27_nonlinear'))
    if selected('v28_direct','DIRECT_LOGISTIC'):
        base=forecast_direct(city,lead,r,pred,base,fit('v28_direct'))
    return .5*v24+.5*base['p']


def build_policy(groups, scorer, source_sha256):
    if not re.fullmatch('[0-9a-f]{64}',source_sha256):
        raise ValueError('INVALID_SOURCE_DIGEST')
    tagged=[(g['meta']['city'],g['meta']['lead_minutes'],r,p) for g in groups for r,p in g['pairs']]
    identities={(c,l,stamp(r['target_utc'])):(r,p) for c,l,r,p in tagged}
    if len(identities)!=len(tagged) or any(not stamp(r['asof'])<stamp(r['target_utc'])<=stamp(r['checked_at']) for c,l,r,p in tagged):
        raise ValueError('INVALID_POLICY_COHORT')
    times=sorted({k[2] for k in identities})
    if len(times)<20:
        raise ValueError('INSUFFICIENT_POLICY_EVIDENCE')
    v,s,_=WINDOWS[-1];vs,ts=times[int(v*len(times))],times[int(s*len(times))]
    tc=min(stamp(r['asof']) for c,l,r,p in tagged if vs<=stamp(r['target_utc'])<ts)
    sc=min(stamp(r['asof']) for c,l,r,p in tagged if stamp(r['target_utc'])>=ts)
    pool=[(c,l,r,p) for c,l,r,p in tagged if stamp(r['target_utc'])<vs and stamp(r['checked_at'])<=tc]
    policies={};scored=[]
    for group in groups:
        city,lead=group['meta']['city'],group['meta']['lead_minutes']
        if not any(stamp(r['target_utc'])>=ts for r,p in group['pairs']):
            continue
        result=scorer(group['pairs'],pool=pool,city=city,lead=lead,boundaries=(vs,ts,tc,sc),audit=True)
        if result.get('walkforward_rows'):
            policies[f'{city}:{lead}']=extract_policy(result,sc.isoformat())
            scored.extend(result['walkforward_rows'])
    full,meta=complete_rows(groups,pool,(vs,ts,tc,sc),None,scored,VERSIONS,summarize)
    if len(full)!=sum(t>=ts for c,l,t in identities):
        raise ValueError('POLICY_COHORT_MISMATCH')
    maximum=0.
    for item in full:
        c,l,t=item['city'],item['lead_minutes'],stamp(item['target_utc'])
        key=f'{c}:{l}'
        if key not in policies:
            policies[key]=dict(kind=meta['sparse_selected'],selection_cutoff=sc.isoformat(),fit=meta['fit'])
        r,p=identities[c,l,t]
        q=predict_policy(c,l,r,p,policies[key]);expected=item['probabilities']['V30']
        if not math.isfinite(q) or abs(q-expected)>1e-12:
            raise ValueError(f'POLICY_PARITY_MISMATCH:{key}:{t.isoformat()}')
        maximum=max(maximum,abs(q-expected))
    return dict(schema=SCHEMA,source_sha256=source_sha256,feature_schema='V23_ASOS_LAMP_V1',
                training_label_cutoff=tc.isoformat(),selection_label_cutoff=sc.isoformat(),
                policies=policies,parity=dict(pairs=len(full),max_abs_probability_error=maximum),
                shadow_only=True,live_ready=False,real_orders_enabled=False)


def save_policy(path,artifact):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    raw=canonical(artifact);payload=canonical(dict(artifact=artifact,sha256=hashlib.sha256(raw.encode()).hexdigest()))
    temp=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as f:
            temp=f.name;f.write(payload)
        os.replace(temp,path)
    finally:
        if temp and os.path.exists(temp):os.unlink(temp)


def load_policy(path):
    record=json.loads(Path(path).read_text(encoding='utf-8'));artifact=record['artifact']
    if hashlib.sha256(canonical(artifact).encode()).hexdigest()!=record.get('sha256'):
        raise ValueError('POLICY_DIGEST_MISMATCH')
    if artifact.get('schema')!=SCHEMA or artifact.get('shadow_only') is not True or artifact.get('live_ready') is not False or artifact.get('real_orders_enabled') is not False:
        raise ValueError('INVALID_RESEARCH_POLICY')
    return artifact


def main():
    from .hourly_v19_archive import score_group, CITIES, LEAD_MINUTES
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--days',type=int,default=90)
    parser.add_argument('--end-utc',required=True)
    parser.add_argument('--cache-dir',type=Path,default=Path('data/weather/v19_archive_cache'))
    parser.add_argument('--output',type=Path,default=Path('data/weather/v33-shadow-policy.json'))
    args=parser.parse_args();end=stamp(args.end_utc)
    if not 1<=args.days<=90:parser.error('days must be 1..90')
    identity=dict(start=(end-timedelta(days=args.days)).isoformat(),end=end.isoformat(),cities=list(CITIES),leads=list(LEAD_MINUTES),feature_version='V23_ASOS_LAMP_V1')
    path=args.cache_dir/'fast_pairs_v23'/(hashlib.sha256(canonical(identity).encode()).hexdigest()+'.json')
    payload=read_pairs(path,identity)
    artifact=build_policy(payload['groups'],score_group,hashlib.sha256(path.read_bytes()).hexdigest())
    save_policy(args.output,artifact)
    if load_policy(args.output)!=artifact:raise ValueError('POLICY_ROUNDTRIP_MISMATCH')
    print(json.dumps(dict(status='RESEARCH_POLICY_EXPORTED',groups=len(artifact['policies']),parity=artifact['parity'],live_ready=False,real_orders_enabled=False,output=str(args.output)),indent=2))


if __name__=='__main__':
    main()
