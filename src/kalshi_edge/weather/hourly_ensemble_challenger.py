"""Read-only challenger on actual frozen production forecasts and audited outcomes."""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

MIN_TRAIN = 48
MIN_TEST = 24
EPS = 1e-8


def utc(s):
    t = datetime.fromisoformat(s.replace('Z', '+00:00'))
    if t.utcoffset() is None:
        raise ValueError('NAIVE_TIME')
    return t.astimezone(timezone.utc)


def number(x, lo, hi):
    if type(x) not in (int, float) or not math.isfinite(x) or not lo <= x <= hi:
        raise ValueError('INVALID_NUMBER')
    return float(x)


def inputs(r):
    m = number(r['mean'], -129, 159)
    c = number(r['current'], -129, 159)
    s = number(r['sigma'], .001, 30)
    return m, c, s


def center(r, w):
    m, c, _ = inputs(r)
    return (1-w)*m+w*c


def fit(rows, family):
    if len(rows) < MIN_TRAIN or family not in ('adaptive', 'physics'):
        raise ValueError('INSUFFICIENT_TRAINING')
    # Select fixed convex weights and estimate a recency-weighted residual
    # bias and uncertainty. The paired errors retain cross-model dependence.
    weights = [2**(-(len(rows)-1-i)/48) for i in range(len(rows))]
    total = sum(weights)
    best = None
    for w in (0., .25, .5, .75, 1.):
        for v in ((0., .25, .5) if family == 'physics' else (0.,)):
            if v and any(r.get('physical') is None for r in rows):
                continue
            means = [(1-v)*center(r,w)+v*number(r['physical'],-129,159) if v else center(r,w) for r in rows]
            errors = [number(r['actual'],-129,159)-m for r,m in zip(rows,means)]
            bias = max(-3.,min(3.,sum(a*max(-6.,min(6.,e)) for a,e in zip(weights,errors))/(total+8)))
            ratio = math.sqrt(sum(a*((e-bias)/max(.25,inputs(r)[2]))**2 for a,e,r in zip(weights,errors,rows))/total)
            scale = max(.5,min(2.,ratio))
            p = dict(w=w,v=v,bias=bias,scale=scale)
            cost = sum(a*crps(*predict(r,p)[:2],r['actual']) for a,r in zip(weights,rows))/total+.005*(w+v)
            if best is None or cost < best[0]:
                best = cost,p
    return best[1]


def predict(r, params):
    m, _, s = inputs(r)
    w,v,b,scale = (params[k] for k in ('w','v','bias','scale'))
    mu = center(r,w)
    if v:
        mu = (1-v)*mu+v*number(r['physical'],-129,159)
    mu = max(-129.,min(159.,mu+b))
    sig = max(.25,s*scale)
    strike = number(r['strike'],-129,159)
    p = .5*math.erfc((strike-mu)/(sig*math.sqrt(2)))
    return mu,sig,max(EPS,min(1-EPS,p))


def crps(m,s,y):
    z=(y-m)/s
    return s*(z*math.erf(z/math.sqrt(2))+math.sqrt(2/math.pi)*math.exp(-z*z/2)-1/math.sqrt(math.pi))


def scores(rows, params=None):
    values=[]
    for r in rows:
        m,s,p = (r['mean'],r['sigma'],r['p']) if params is None else predict(r,params)
        y=r['actual']; outcome=r['outcome']
        q=max(EPS,min(1-EPS,p))
        values.append((abs(m-y),crps(m,s,y),(p-outcome)**2,-math.log(q if outcome else 1-q),int((p>=.5)==bool(outcome)),int(abs(m-y)<=1.64485362695*s)))
    return dict(hours=len(rows),**{k:sum(col)/len(rows) for k,col in zip(('mae_f','crps','brier','log_loss','accuracy','coverage_90'),zip(*values))})


def evaluate(rows):
    report=dict(status='INSUFFICIENT_EVIDENCE',hours=len(rows),eligible_for_live_promotion=False,real_orders_enabled=False)
    try:
        ordered=sorted(rows,key=lambda r:utc(r['target_utc']))
        targets=set()
        for r in ordered:
            t,a,c=(utc(r[k]) for k in ('target_utc','asof','checked_at'))
            if t in targets or not a<t<=c:
                raise ValueError('INVALID_CHRONOLOGY')
            targets.add(t); inputs(r)
            number(r['actual'],-129,159); number(r['strike'],-129,159); number(r['p'],0,1)
            if type(r['outcome']) is not int or r['outcome'] not in (0,1) or r['outcome']!=int(r['actual']>=r['strike']):
                raise ValueError('INVALID_OUTCOME')
        n=len(ordered); i=int(n*.6); j=int(n*.8)
        if min(j-i,n-j)<MIN_TEST or i<MIN_TRAIN:
            return report
        validation, final=ordered[i:j],ordered[j:]
        def prior(prefix, cutoff):
            return [r for r in prefix if utc(r['checked_at'])<=utc(cutoff)]
        train=prior(ordered[:i],validation[0]['asof']); refit=prior(ordered[:j],final[0]['asof'])
        if min(len(train),len(refit))<MIN_TRAIN:
            return report
        families=['adaptive']
        if all(r.get('physical') is not None for r in ordered):
            families.append('physics')
        choices={f:fit(train,f) for f in families}
        val={f:scores(validation,p) for f,p in choices.items()}
        chosen=min(families,key=lambda f:(val[f]['brier'],val[f]['log_loss'],val[f]['crps']))
        params=fit(refit,chosen)
        old,new=scores(final),scores(final,params)
        report.update(status='RESEARCH_SCORED',family=chosen,validation=val,params=params,incumbent=old,candidate=new,train_hours=len(train),refit_hours=len(refit),test_start=final[0]['target_utc'],verdict='CHALLENGER_IMPROVED' if all(new[k]<old[k] for k in ('mae_f','crps','brier','log_loss')) and new['accuracy']>=old['accuracy'] else 'NO_CLEAR_IMPROVEMENT')
        return report
    except (ValueError,KeyError,TypeError,OverflowError,ZeroDivisionError):
        return {**report,'status':'INVALID_EVIDENCE'}



def evaluate_archive_transfer(rows):
    """Exploratory transfer across index configurations, not live evidence.

    Each input forecast was reconstructed within its original configuration.
    Only the bounded postprocessing model is shared across configurations.
    No station observations or physical forecasts are invented.
    """
    from collections import Counter
    metadata = dict(
        scope='CROSS_CONFIGURATION_ARCHIVE_TRANSFER',
        original_publication_times_verified=False,
        eligible_for_live_promotion=False,
        real_orders_enabled=False,
        config_counts={}, final_config_counts={},
    )
    try:
        for row in rows:
            cfg = row['source_config_version']
            if not isinstance(cfg, str) or not cfg or row.get('physical') is not None:
                raise ValueError('INVALID_ARCHIVE_TRANSFER_EVIDENCE')
        metadata['config_counts'] = dict(sorted(Counter(
            r['source_config_version'] for r in rows).items()))
        result = evaluate(rows)
        if result['status'] == 'RESEARCH_SCORED':
            cutoff = utc(result['test_start'])
            metadata['final_config_counts'] = dict(sorted(Counter(
                r['source_config_version'] for r in rows
                if utc(r['target_utc']) >= cutoff).items()))
        return {**result, **metadata}
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return dict(status='INVALID_EVIDENCE', hours=len(rows), **metadata)


def compare_database(path):
    from .hourly_forward import _frozen, _outcome, _sha
    report=dict(status='NO_LOCAL_DATABASE',groups=[],real_orders_enabled=False,eligible_for_live_promotion=False)
    if not path.is_file():
        return report
    groups=defaultdict(list)
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as conn:
        conn.execute('PRAGMA query_only=ON')
        tables={r[0] for r in conn.execute('SELECT name FROM sqlite_master WHERE type="table"')}
        if not {'weather_hourly_forward_snapshots','weather_hourly_forward_outcomes'}<=tables:
            return {**report,'status':'NO_FROZEN_PAIRS'}
        physics={}
        if 'weather_hourly_physical_pairs' in tables:
            for city,target,lead,at,cfg,raw,digest in conn.execute('SELECT city,target_utc,lead_minutes,asof,config_version,frozen_json,frozen_sha FROM weather_hourly_physical_pairs'):
                if _sha(raw)!=digest:
                    raise ValueError('TAMPERED_PHYSICAL_PAIR')
                q=json.loads(raw)
                if (q['city'],q['target_utc'],q['lead_minutes'],q['asof'],q['config_version'])!=(city,target,lead,at,cfg):
                    raise ValueError('INVALID_PHYSICAL_IDENTITY')
                if all(utc(q['model_runs'][m])<=utc(q['model_receipts'][m])<=utc(at) for m in ('HRRR','NBM')) and utc(q['source_received_at'])<=utc(at)<utc(target):
                    physics[(city,target,lead,cfg)]=q
        sql='''SELECT s.city,s.event_ticker,s.market_ticker,s.target_utc,s.lead_bucket,s.asof,s.forecast_json,s.forecast_sha,o.result,o.observed_index_f,o.observed_event_ms,o.checked_at,o.index_config_version,o.source_index_raw,o.source_index_sha,o.market_raw,o.market_sha FROM weather_hourly_forward_snapshots s JOIN weather_hourly_forward_outcomes o ON s.city=o.city AND s.event_ticker=o.event_ticker AND s.market_ticker=o.market_ticker ORDER BY s.target_utc'''
        for city,event,ticker,target,lead,at,raw,digest,*out in conn.execute(sql):
            f=_frozen(raw,digest)
            if (f['city'],f['event_ticker'],f['market_ticker'],f['target_utc'],f['lead_bucket'],f['asof'])!=(city,event,ticker,target,lead,at):
                raise ValueError('INVALID_FORWARD_IDENTITY')
            match=_outcome(tuple(out),f)
            if match is None:
                continue
            cfg=f['source_config_version']; q=physics.get((city,target,lead,cfg)); physical=None
            if q and utc(q['asof'])==utc(at) and q['source_event_ms']==f['source_event_ms'] and utc(q['source_received_at'])==utc(f['source_received_at']):
                physical=(number(q['hrrr_f'],-129,159)+number(q['nbm_f'],-129,159))/2
            groups[(city,lead,cfg,f['model_kind'])].append(dict(target_utc=target,asof=at,checked_at=out[3],current=json.loads(f['index_payload'])['v'],mean=f['predicted_index_f'],sigma=f['sigma_f'],p=f['probability_yes'],strike=f['threshold_f'],actual=match[1],outcome=match[0],physical=physical))
    report['groups']=[dict(city=k[0],lead_minutes=k[1],config_version=k[2],incumbent_model=k[3],physical_hours=sum(r['physical'] is not None for r in rows),**evaluate(rows)) for k,rows in sorted(groups.items())]
    report['status']='RESEARCH_SCORED' if any(g['status']=='RESEARCH_SCORED' for g in report['groups']) else 'INSUFFICIENT_EVIDENCE'
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',type=Path,default=None)
    args=parser.parse_args()
    if args.db is None:
        from .status import weather_database_path
        args.db=weather_database_path(Path.cwd() / 'data' / 'bootstrap')
    try:
        report=compare_database(args.db)
    except (ValueError,KeyError,TypeError,sqlite3.Error,OSError) as exc:
        report=dict(status='SOURCE_AUDIT_ERROR',reason=str(exc),groups=[],eligible_for_live_promotion=False,real_orders_enabled=False)
    print(json.dumps(report,indent=2,allow_nan=False))
    return int(report['status']=='SOURCE_AUDIT_ERROR')


if __name__=='__main__':
    raise SystemExit(main())
