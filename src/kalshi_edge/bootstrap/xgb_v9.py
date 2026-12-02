"""V9 distributional research. No live model or trading changes."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import sys

import numpy as np

from .labels import normalize_market_label
from .platonic import _logit,_metrics,research_folds
from .xgb_v4 import split_calibration,choose_gate,gate_metrics
from .xgb_v5 import FILENAME,load_frozen
from .xgb_v5_historical import development_count,replay_frozen
from .xgb_v8 import _summaries
from .xgb_v6 import load_saved_pairs

NS=1_000_000_000
LEVELS=np.array([.05,.25,.5,.75,.95])


def verified_expiration(payload,row):
    """Underlying expiration value, not the binary contract payout."""
    label=normalize_market_label(payload)
    market=payload.get("market",payload)
    raw=market.get("expiration_value")
    price=float(raw) if raw not in (None,"") else math.nan
    strike=row.features["strike"]
    if (label.ticker!=row.market_ticker or not math.isclose(label.strike,strike,rel_tol=1e-9)
        or label.close_ts_ns-row.checkpoint_ts_ns!=480*NS
        or label.result!=("yes" if row.label_yes else "no")
        or not math.isfinite(price) or not .5*strike<=price<=2*strike):
        raise ValueError("invalid continuous expiration identity/value")
    above=price>=strike if label.strike_type=="greater_or_equal" else price>strike
    if above!=bool(row.label_yes):
        raise ValueError("expiration value contradicts official binary outcome")
    return price


def distribution_probabilities(quantiles,strike_z):
    from scipy.special import ndtr
    from scipy.stats import t
    a=np.asarray(quantiles,dtype=float)
    z=np.asarray(strike_z,dtype=float)
    if a.ndim!=2 or a.shape!=(len(z),5) or not np.isfinite(a).all() or not np.isfinite(z).all():
        raise ValueError("invalid distribution parameters")
    # Rearrange crossing quantiles, then enforce strictly increasing knots.
    q=np.sort(a,axis=1)
    for j in range(1,5):
        q[:,j]=np.maximum(q[:,j],q[:,j-1]+1e-6)
    cdf=np.array([np.interp(v,row,LEVELS) for v,row in zip(z,q)])
    left=z<q[:,0]
    right=z>q[:,-1]
    cdf[left]=.05*np.exp(np.clip((z[left]-q[left,0])/(q[left,1]-q[left,0]),-700,0))
    cdf[right]=1-.05*np.exp(np.clip(-(z[right]-q[right,-1])/(q[right,-1]-q[right,-2]),-700,0))
    median=q[:,2]
    iqr=np.maximum(q[:,3]-q[:,1],1e-6)
    gaussian=ndtr((median-z)/(iqr/1.3489795))
    student=t.sf((z-median)/(iqr/(2*t.ppf(.75,df=5))),df=5)
    return {"quantile_cdf":np.clip(1-cdf,1e-7,1-1e-7),
            "gaussian":np.clip(gaussian,1e-7,1-1e-7),
            "student_t":np.clip(student,1e-7,1-1e-7)}


def _coordinates(x,names):
    x=np.asarray(x,dtype=float)
    names=list(names)
    if x.ndim!=2 or x.shape[1]!=len(names) or not np.isfinite(x).all() or len(set(names))!=len(names):
        raise ValueError("invalid features")
    close,strike,vol=(x[:,names.index(k)] for k in ("btc_close","strike","btc_realized_vol_60s"))
    if np.any((close<=0)|(strike<=0)|(vol<0)):
        raise ValueError("invalid causal price or volatility")
    scale=np.maximum(vol*np.sqrt(480.),.0001)
    return close,scale,np.log(strike/close)/scale


def _fit(x,y,price,names,enc,cal,gate,*,rounds,threads):
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.linear_model import LogisticRegression
    from threadpoolctl import threadpool_limits
    from xgboost import XGBClassifier

    close,scale,z=_coordinates(x,names)
    target=np.log(price/close)/scale
    good=enc[np.isfinite(target[enc])]
    if len(good)<max(100,int(.8*len(enc))):
        raise ValueError("insufficient continuous training targets")
    with threadpool_limits(limits=threads):
        models=[HistGradientBoostingRegressor(loss="quantile",quantile=float(level),max_iter=rounds,
                    learning_rate=.05,max_leaf_nodes=15,min_samples_leaf=30,l2_regularization=4.,
                    early_stopping=False,random_state=73115).fit(x[good],target[good])
                for level in LEVELS]
        baseline=XGBClassifier(n_estimators=160,max_depth=4,learning_rate=.035,min_child_weight=20,
                    reg_lambda=12.,subsample=.85,colsample_bytree=.85,tree_method="hist",
                    n_jobs=threads,random_state=73115,eval_metric="logloss").fit(x[enc],y[enc])
        def raw(idx):
            quant=np.column_stack([m.predict(x[idx]) for m in models])
            return {**distribution_probabilities(quant,z[idx]),"binary_xgb":baseline.predict_proba(x[idx])[:,1]}
        pc=raw(cal)
        pg=raw(gate)
        calibrators={k:LogisticRegression(max_iter=500).fit(_logit(p).reshape(-1,1),y[cal]) for k,p in pc.items()}
        thresholds={k:choose_gate(y[gate],calibrators[k].predict_proba(_logit(p).reshape(-1,1))[:,1])["threshold"] for k,p in pg.items()}
    return models,baseline,calibrators,thresholds


def _score(stage,x,names,threads):
    from threadpoolctl import threadpool_limits
    _,_,z=_coordinates(x,names)
    models,baseline,calibrators,_=stage
    with threadpool_limits(limits=threads):
        quant=np.column_stack([m.predict(x) for m in models])
        raw={**distribution_probabilities(quant,z),"binary_xgb":baseline.predict_proba(x)[:,1]}
        values={k:calibrators[k].predict_proba(_logit(p).reshape(-1,1))[:,1] for k,p in raw.items()}
    return values,quant


def _diagnostics(x,price,names,quant):
    close,scale,_=_coordinates(x,names)
    target=np.log(price/close)/scale
    mask=np.isfinite(target)
    if not mask.any():
        return dict(target_count=0,pinball_loss=None)
    error=target[mask,None]-quant[mask]
    loss=np.maximum(LEVELS*error,(LEVELS-1)*error)
    ordered=np.sort(quant[mask],axis=1)
    return dict(target_count=int(mask.sum()),pinball_loss=float(loss.mean()),
                raw_crossing_rate=float(np.mean(np.any(np.diff(quant[mask],axis=1)<0,axis=1))),
                interval_90_coverage=float(np.mean((target[mask]>=ordered[:,0])&(target[mask]<=ordered[:,-1]))),
                interval_50_coverage=float(np.mean((target[mask]>=ordered[:,1])&(target[mask]<=ordered[:,3]))),
                median_absolute_error_bps=float(np.median(np.abs(target[mask]-ordered[:,2])*scale[mask]*10000)))


def run_experiment(x,y,price,names,*,rounds=120,threads=4):
    x,y,price=np.asarray(x,dtype=float),np.asarray(y),np.asarray(price,dtype=float)
    if (y.shape!=(len(x),) or price.shape!=y.shape or not np.isin(y,[0,1]).all()
        or np.any(np.isinf(price)) or np.any(price[np.isfinite(price)]<=0) or min(rounds,threads)<1):
        raise ValueError("invalid targets or settings")
    _coordinates(x,names)
    pooled={}
    labels=[]
    indices=[]
    quants=[]
    reports=[]
    for enc,tune,cal,val in research_folds(len(y)):
        calibration,gate=split_calibration(cal)
        stage=_fit(x,y,price,names,enc,calibration,gate,rounds=rounds,threads=threads)
        values,quant=_score(stage,x[val],names,threads)
        # Report fixed variants separately; no adaptive selection.
        # The existing tuning embargo/window is preserved for comparability.
        for k,p in values.items():
            pooled.setdefault(k,[]).extend(p)
        labels.extend(y[val])
        indices.extend(val)
        quants.extend(quant)
        reports.append(dict(fit=len(enc),unused_tuning=len(tune),calibration=len(calibration),
                            gate=len(gate),validation=len(val),thresholds=stage[3],
                            metrics={k:_metrics(y[val],p) for k,p in values.items()},
                            gate_metrics={k:gate_metrics(y[val],p,stage[3][k]) for k,p in values.items()}))
    idx=np.asarray(indices)
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,evaluated_markets=len(idx),
                folds=reports,distribution_diagnostics=_diagnostics(x[idx],price[idx],names,np.asarray(quants)),
                **_summaries(np.asarray(labels),{k:np.asarray(v) for k,v in pooled.items()},"binary_xgb"))


def select_target_source(official,proxy,first_fit,*,official_only=False):
    """Never impute official targets; retain V9's original fallback by default."""
    official=np.asarray(official,dtype=float)
    proxy=np.asarray(proxy,dtype=float)
    if official.shape!=proxy.shape:
        raise ValueError("target shape mismatch")
    if official_only or np.isfinite(official[first_fit]).mean()>=.95:
        return official,"KALSHI_ARCHIVED_EXPIRATION_VALUE"
    return proxy,"BINANCE_PRICE_10_SECONDS_BEFORE_CLOSE_PROXY"


def load_targets(root,frozen,*,official_only=False):
    """Read only already-consumed groups in exact V5 dataset."""

    import pyarrow.parquet as pq
    from .training import _verified_dataset_metadata,_metadata_groups,_previous_lockbox_end_ts_ns,_table_to_rows,_group
    from .leakage import audit_dataset_rows

    path,_,_,names,hashes=_verified_dataset_metadata(root)
    m=frozen.metadata
    groups=_metadata_groups(path)
    end=_previous_lockbox_end_ts_ns(root)
    if (end is None or hashes["derived/features.parquet"]!=m["dataset_sha256"]
        or list(names)!=m["feature_names"] or max(g[2] for g in groups)+900*NS!=m["trained_through_ns"]):
        raise ValueError("exact consumed historical dataset cannot be verified")
    allowed={g[0] for g in groups if g[2]<=end}
    if not allowed:
        raise ValueError("no consumed historical groups")
    cutoff=max(g[2] for g in groups if g[0] in allowed)
    if any(g[1]<=cutoff for g in groups if g[0] not in allowed):
        raise ValueError("consumed/protected group overlap")
    cols=["market_ticker","market_date","split_group_id","checkpoint_ts_ns","label_yes",*names]
    cols.extend(k for k in pq.read_schema(path).names if k.startswith("source_ts__"))
    table=pq.read_table(path,columns=cols,filters=[("checkpoint_ts_ns","<=",cutoff),
                                                   ("seconds_remaining","in",[480.] if official_only else [480.,10.])])
    rows=tuple(r for r in _table_to_rows(table,names) if _group(r) in allowed)
    if not rows or not audit_dataset_rows(rows).passed:
        raise ValueError("checkpoint rows failed leakage audit")
    early=sorted((r for r in rows if r.features["seconds_remaining"]==480.),key=lambda r:r.checkpoint_ts_ns)
    late_rows=[r for r in rows if r.features["seconds_remaining"]==10.]
    late={r.market_ticker:r for r in late_rows}
    if len(late)!=len(late_rows):
        raise ValueError("duplicate late target checkpoints")
    n=development_count(m)
    if len(early)<=n or len({_group(r) for r in early})!=len(early) or any(
            a.checkpoint_ts_ns>=b.checkpoint_ts_ns for a,b in zip(early,early[1:])):
        raise ValueError("invalid original development prefix")
    official=np.full(len(early),np.nan)
    proxy=np.full(len(early),np.nan)
    counts=Counter()
    for i,row in enumerate(early):
        ticker=row.market_ticker
        if not re.fullmatch(r"KXBTC15M-[A-Z0-9-]+",ticker):
            raise ValueError("unexpected ticker")
        relative=f"raw/kalshi/markets/{ticker}.json"
        try:
            raw=(root/relative).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=hashes.get(relative):
                raise ValueError("raw hash differs from original dataset provenance")
            official[i]=verified_expiration(json.loads(raw),row)
            counts["verified_expiration"]+=1
        except (OSError,ValueError,TypeError,KeyError):
            counts["expiration_missing_or_invalid"]+=1
        r=late.get(ticker)
        if (r is not None and _group(r)==_group(row) and r.label_yes==row.label_yes
            and r.checkpoint_ts_ns-row.checkpoint_ts_ns==470*NS
            and r.features["strike"]==row.features["strike"]
            and r.features["btc_close"]>0):
            proxy[i]=r.features["btc_close"]
    # Select target source on the earliest training prefix only, before
    # validation, not based on which proxy agrees with binary labels.
    first_fit=research_folds(n)[0][0]
    official_coverage=float(np.isfinite(official[first_fit]).mean())
    price,source=select_target_source(official,proxy,first_fit,official_only=official_only)
    valid=np.isfinite(price)
    y=np.asarray([r.label_yes for r in early])
    strike=np.asarray([r.features["strike"] for r in early])
    return early,n,names,price,dict(source=source,counts=dict(counts),
        first_fit_official_coverage=official_coverage,continuous_target_count=int(valid.sum()),
        target_sign_agreement=float(np.mean((price[valid]>=strike[valid])==y[valid])) if valid.any() else None,
        target_source_is_proxy=source.startswith("BINANCE"))


def run(root,rounds=120,threads=4,*,official_only=False,experiment=None,fit=None,score=None):
    from .live import load_default_bundle
    from .evaluate import _predict_bundle_candidate,_holdout_executor
    from .final_history import _forecasts
    from .forward_feature_evidence_480 import load_forward_snapshot
    from .features import derive_causal_interactions

    root=Path(root).resolve()
    frozen=load_frozen(root/FILENAME)
    bundle=load_default_bundle(root)
    version="V10" if official_only else "V9"
    experiment=run_experiment if experiment is None else experiment
    fit=_fit if fit is None else fit
    score=_score if score is None else score
    print(f"{version}: verify continuous targets against original dataset provenance",file=sys.stderr,flush=True)
    rows,n,names,price,audit=load_targets(root,frozen,official_only=official_only)
    x=np.asarray([[r.features[k] for k in names] for r in rows])
    y=np.asarray([r.label_yes for r in rows])
    print(f"{version}: three chronological distribution folds",file=sys.stderr,flush=True)
    development=experiment(x[:n],y[:n],price[:n],names,rounds=rounds,threads=threads)
    w=n//10
    enc=np.arange(n-3*w-4)
    cal,gate=split_calibration(np.arange(n-2*w,n))
    print(f"{version}: final distribution refit and incumbent replay",file=sys.stderr,flush=True)
    stage=fit(x[:n],y[:n],price[:n],names,enc,cal,gate,rounds=rounds,threads=threads)
    tail=rows[n:]
    with _holdout_executor() as executor:
        q=np.asarray(_predict_bundle_candidate(bundle,tail,structural_executor=executor,gpu_backends={}))
    p=replay_frozen(frozen,tail)
    values,quant=score(stage,x[n:],names,threads)
    values.update(incumbent=q,v5=p)
    historical=dict(**_summaries(y[n:],values,"incumbent"),scored_markets=len(tail),
                    distribution_diagnostics=_diagnostics(x[n:],price[n:],names,quant),
                    frozen_gate={k:gate_metrics(y[n:],values[k],t) for k,t in stage[-1].items()},
                    live_fusion_replayed=False)
    mask=np.asarray([r.checkpoint_ts_ns>bundle.boundaries.calibration_end_ts_ns for r in tail])
    if mask.any():
        historical["after_incumbent_calibration"]=_summaries(y[n:][mask],{k:v[mask] for k,v in values.items()},"incumbent")
    pairs,meta=load_saved_pairs(root)
    finals={f.scheduled_ts_ns:f for f in _forecasts(root) if f.checkpoint_seconds==480}
    valid=[]
    for yy,pp,qq,ts,bid,ask,issued,fusion in pairs:
        try:
            snap=load_forward_snapshot(root,finals[ts])
            features={**snap.features,**derive_causal_interactions(snap.features)}
            vector=[features[k] for k in names]
            if not np.isfinite(vector).all():
                raise ValueError("nonfinite features")
            valid.append((yy,pp,qq,vector))
        except (OSError,ValueError,KeyError,TypeError):
            continue
    live=dict(meta,scored_markets=len(valid),feature_replay_excluded=len(pairs)-len(valid),prospective=False)
    if valid:
        yy,pp,qq,xx=zip(*valid)
        pred,_=score(stage,np.asarray(xx),names,threads)
        pred.update(incumbent=np.asarray(qq),v5=np.asarray(pp))
        live.update(_summaries(np.asarray(yy),pred,"incumbent"),
                    frozen_gate={k:gate_metrics(np.asarray(yy),pred[k],t) for k,t in stage[-1].items()})
    return dict(status="HISTORICAL_RESEARCH_ONLY",promotion_allowed=False,production_changed=False,
                protected_lockbox_used=False,target_audit=audit,development_markets=n,
                development=development,reserved_history=historical,saved_live_history=live,
                dataset_sha256=frozen.metadata["dataset_sha256"],v5_sha256=frozen.metadata["sha256"],
                incumbent_sha256=bundle.bundle_sha256,rounds=rounds)


def main():
    from .config import BootstrapSettings
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--rounds",type=int,default=120)
    parser.add_argument("--threads",type=int,default=4)
    args=parser.parse_args()
    print(json.dumps(run(args.root,args.rounds,args.threads),indent=2,allow_nan=False))


if __name__=="__main__":
    main()
