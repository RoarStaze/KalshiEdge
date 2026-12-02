"""V17: probability-path price discovery and causal cross-market context."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys

import numpy as np

from .platonic import _logit,_metrics,research_folds
from .xgb_v4 import split_calibration,choose_gate,gate_metrics
from .xgb_v5 import FILENAME,load_frozen
from .xgb_v5_historical import replay_frozen
from .xgb_v8 import _summaries
from .xgb_v11 import CHECKPOINTS,load_sequences
from .xgb_v15 import _Tree,_Model

NS=1_000_000_000
LAGS=(1,2,4,8)
MIN_RELEASE_DELAY=60*NS
SEED=73115


def _inputs(x,names):
    x=np.asarray(x,dtype=float)
    names=list(names)
    if (x.ndim!=3 or x.shape[1]!=len(CHECKPOINTS) or x.shape[2]!=len(names)
        or len(set(names))!=len(names) or not np.isfinite(x).all()):
        raise ValueError("invalid checkpoint feature tensor")
    required=("kalshi_mid","kalshi_quote_available","kalshi_last_trade_yes",
              "kalshi_trade_available","btc_normalized_distance","btc_distance_bps")
    if not set(required).issubset(names):
        raise ValueError("missing probability-path features")
    return x,{k:i for i,k in enumerate(names)}


def _probability(x,ix):
    mid=x[:,:,ix["kalshi_mid"]]
    trade=x[:,:,ix["kalshi_last_trade_yes"]]
    q=(x[:,:,ix["kalshi_quote_available"]]>0)&(mid>=0)&(mid<=1)
    t=(x[:,:,ix["kalshi_trade_available"]]>0)&(trade>=0)&(trade<=1)
    return np.where(q,mid,np.where(t,trade,.5)),q|t,q


def path_features(x,names):
    """One market at a time, with explicit masks for missing observations."""
    from scipy.special import ndtr
    x,ix=_inputs(x,names)
    p,valid,quote=_probability(x,ix)
    out=[]
    keys=None
    for i in range(len(x)):
        v=valid[i]
        q=p[i]
        z=np.clip(x[i,:,ix["btc_normalized_distance"]],-20,20)
        d=x[i,:,ix["btc_distance_bps"]]
        adj=v[:-1]&v[1:]
        change=np.diff(q)
        r=change[adj]
        k=int(v.sum())
        span=float(q[v][-1]-q[v][0]) if k>=2 else 0.
        net=float(q[-1]-q[0]) if v[0] and v[-1] else 0.
        abs_move=float(np.abs(r).sum())
        twice=adj[:-1]&adj[1:]
        corr=0.
        dd=np.diff(d)[adj]
        if len(r)>=3 and np.std(r)>1e-9 and np.std(dd)>1e-9:
            corr=float(np.corrcoef(r,dd)[0,1])
        diffusion=ndtr(z)
        residual=q-diffusion
        # No artificial returns across missing steps; endpoint change remains
        # observable when both endpoints are present, even with interior gaps.
        values=dict(path_coverage=k/len(CHECKPOINTS),path_quote_fraction=float(quote[i].mean()),
            path_adjacent_fraction=float(adj.mean()),path_net=net,path_observed_span=span,
            path_efficiency=abs(net)/abs_move if adj.all() and abs_move>0 else 0.,
            path_total_variation=abs_move,path_range=float(np.ptp(q[v])) if k else 0.,
            path_volatility=float(np.sqrt(np.sum(r*r))),
            path_last_velocity=float(change[-1]) if adj[-1] else 0.,
            path_last_acceleration=float(change[-1]-change[-2]) if twice[-1] else 0.,
            path_mean_acceleration=float(np.diff(change)[twice].mean()) if twice.any() else 0.,
            path_reversal_fraction=float(np.mean((change[:-1]*change[1:])[twice]<0)) if twice.any() else 0.,
            path_crossings=float(np.sum(((q[:-1]>=.5)!=(q[1:]>=.5))&adj)),
            path_final_side_fraction=float(np.mean((q[v]>=.5)==(q[-1]>=.5))) if v[-1] else 0.,
            path_final_available=float(v[-1]),
            path_first_available=float(v[0]),
            path_logit_change=float(_logit(q[-1])-_logit(q[0])) if v[0] and v[-1] else 0.,
            path_btc_move=float(d[-1]-d[0]),
            path_btc_velocity=float(d[-1]-d[-2]),
            path_btc_kalshi_correlation=corr,
            path_direction_agreement=float(np.mean(np.sign(r)==np.sign(dd))) if len(r) else 0.,
            path_final_divergence=float(residual[-1]) if v[-1] else 0.,
            path_mean_divergence=float(residual[v].mean()) if k else 0.,
            path_divergence_change=float(residual[-1]-residual[0]) if v[0] and v[-1] else 0.,
            path_divergence_velocity=float(residual[-1]-residual[-2]) if adj[-1] else 0.)
        # Explicit shorter windows using only available endpoints.
        for steps in (1,2,3,6):
            j=len(q)-1-steps
            values[f"path_change_{steps}m"]=float(q[-1]-q[j]) if v[-1] and v[j] else 0.
            values[f"path_available_{steps}m"]=float(v[-1] and v[j])
        if "kalshi_spread" in ix:
            spread=np.maximum(x[i,:,ix["kalshi_spread"]],0.)
            values["path_mean_spread"]=float(spread[quote[i]].mean()) if quote[i].any() else 0.
            values["path_spread_change"]=float(spread[-1]-spread[0]) if quote[i,0] and quote[i,-1] else 0.
        if keys is None:
            keys=tuple(values)
        out.append([values[k] for k in keys])
    a=np.asarray(out,dtype=float)
    if not len(a) or not np.isfinite(a).all():
        raise ValueError("empty or invalid probability path features")
    return a,keys


def preceding_context(x,names,t,y,available):
    """Use exact previous market slots and only explicitly released outcomes."""
    x,ix=_inputs(x,names)
    t,y,available=np.asarray(t),np.asarray(y),np.asarray(available)
    if (t.shape!=(len(x),) or y.shape!=t.shape or available.shape!=t.shape
        or not np.issubdtype(t.dtype,np.integer) or not np.issubdtype(available.dtype,np.integer)
        or np.any(np.diff(t)<=0) or not np.isin(y,[0,1]).all()
        or np.any((available!=0)&(available<t+480*NS))):
        raise ValueError("invalid historical timestamp or settlement identity")
    p,valid,_=_probability(x,ix)
    index={int(ts):i for i,ts in enumerate(t)}
    data=[]
    keys=None
    for i,ts in enumerate(t):
        values={}
        released=[]
        for lag in LAGS:
            j=index.get(int(ts)-lag*900*NS)
            present=j is not None
            has_p=present and bool(valid[j,-1])
            both=present and bool(valid[j,0] and valid[j,-1])
            known=present and 0<int(available[j])<=int(ts)-MIN_RELEASE_DELAY
            if known:
                released.append(2*int(y[j])-1)
            fields=dict(present=float(present),prob_available=float(has_p),
                prob_centered=float(p[j,-1]-.5) if has_p else 0.,
                probability_change=float(p[j,-1]-p[j,0]) if both else 0.,
                probability_change_available=float(both),
                btc_distance_bps=float(x[j,-1,ix["btc_distance_bps"]]) if present else 0.,
                result_available=float(known),
                result_signed=float(2*int(y[j])-1) if known else 0.)
            values.update({f"lag{lag}_{k}":v for k,v in fields.items()})
        values["prior_result_count"]=float(len(released))
        values["prior_result_mean"]=float(np.mean(released)) if released else 0.
        if keys is None:
            keys=tuple(values)
        data.append([values[k] for k in keys])
    a=np.asarray(data,dtype=float)
    if not len(a) or not np.isfinite(a).all():
        raise ValueError("empty or invalid preceding context")
    return a,keys


def settlement_availability(root,rows,frozen):
    """Verify explicit exchange settlement timestamps against raw provenance."""
    from .training import _verified_dataset_metadata
    from .labels import normalize_market_label
    _,_,_,_,hashes=_verified_dataset_metadata(root)
    if hashes["derived/features.parquet"]!=frozen.metadata["dataset_sha256"]:
        raise ValueError("settlement dataset identity changed")
    available=np.zeros(len(rows),dtype=np.int64)
    audit=Counter()
    for i,row in enumerate(rows):
        ticker=row.market_ticker
        if not re.fullmatch(r"KXBTC15M-[A-Z0-9-]+",ticker):
            raise ValueError("unexpected market ticker")
        relative=f"raw/kalshi/markets/{ticker}.json"
        try:
            raw=(root/relative).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=hashes.get(relative):
                raise ValueError("raw market provenance mismatch")
            label=normalize_market_label(json.loads(raw))
            if (label.ticker!=ticker or int(label.result=="yes")!=row.label_yes
                or label.close_ts_ns!=row.checkpoint_ts_ns+480*NS
                or not np.isclose(label.strike,row.features["strike"],rtol=1e-9,atol=0)):
                raise ValueError("settlement identity mismatch")
            if label.settlement_ts_ns is None:
                audit["missing_explicit_settlement_timestamp"]+=1
                continue
            if label.settlement_ts_ns<label.close_ts_ns:
                raise ValueError("settlement predates close")
            available[i]=label.settlement_ts_ns
            audit["verified_explicit_settlement_timestamp"]+=1
        except (OSError,ValueError,TypeError,KeyError,OverflowError):
            audit["invalid_or_unverified_market"]+=1
    return available,dict(counts=dict(audit),receipt_time_verified=False,
        release_margin_seconds=MIN_RELEASE_DELAY//NS)


def _matrices(x,names,t,y,available):
    path,pnames=path_features(x,names)
    context,cnames=preceding_context(x,names,t,y,available)
    snapshot=x[:,-1,:]
    return dict(snapshot_xgb=snapshot,path_xgb=np.column_stack((snapshot,path)),
        context_xgb=np.column_stack((snapshot,context)),
        full_xgb=np.column_stack((snapshot,path,context)),
        path_logistic=np.column_stack((snapshot,path))),pnames,cnames,context


def _fit(v,y,enc,tune,cal,gate,*,rounds,threads,device):
    from sklearn.linear_model import LogisticRegression
    from threadpoolctl import threadpool_limits
    models={}
    calibrators={}
    thresholds={}
    trials={}
    devices={}
    with threadpool_limits(limits=threads):
        for k,a in v.items():
            cols=tuple(range(a.shape[1]))
            if k=="path_logistic":
                model=_Model(cols,.1).fit(a[enc],y[enc],np.ones(len(enc)))
            else:
                model=_Tree(cols,rounds,threads,device).fit(a[enc],y[enc])
                devices[k]=model.actual
            models[k]=model
            p=model.predict(a[tune])
            trials[k]=float(np.mean((p-y[tune])**2))
            cp=model.predict(a[cal])
            lr=LogisticRegression(max_iter=500).fit(_logit(cp).reshape(-1,1),y[cal])
            calibrators[k]=lr
            gp=lr.predict_proba(_logit(model.predict(a[gate])).reshape(-1,1))[:,1]
            thresholds[k]=choose_gate(y[gate],gp)["threshold"]
        selected=min(trials,key=lambda k:(trials[k],k!="snapshot_xgb",k))
        thresholds["tuned"]=thresholds[selected]
    return models,calibrators,thresholds,selected,trials,devices


def _score(stage,v,idx,threads):
    from threadpoolctl import threadpool_limits
    models,calibrators,_,selected,_,_=stage
    with threadpool_limits(limits=threads):
        p={k:calibrators[k].predict_proba(_logit(model.predict(v[k][idx])).reshape(-1,1))[:,1]
           for k,model in models.items()}
    p["tuned"]=p[selected]
    return p


def _context_audit(context,cnames):
    return {k:int(np.sum(context[:,i])) for i,k in enumerate(cnames)
            if k.endswith("_present") or k.endswith("_result_available")}


def _benchmark(v,y,*,rounds,threads,device):
    pooled={}
    labels=[]
    folds=[]
    for enc,tune,cal,val in research_folds(len(y)):
        c,g=split_calibration(cal)
        print(f"V17: fold {len(folds)+1}/3",file=sys.stderr,flush=True)
        stage=_fit(v,y,enc,tune,c,g,rounds=rounds,threads=threads,device=device)
        values=_score(stage,v,val,threads)
        for k,p in values.items():
            pooled.setdefault(k,[]).extend(p)
        labels.extend(y[val])
        folds.append(dict(fit=len(enc),tuning=len(tune),calibration=len(c),gate=len(g),
            validation=len(val),selected=stage[3],tuning_brier=stage[4],training_devices=stage[5],
            thresholds=stage[2],metrics={k:_metrics(y[val],p) for k,p in values.items()},
            gate_metrics={k:gate_metrics(y[val],p,stage[2][k]) for k,p in values.items()}))
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,
        evaluated_markets=len(labels),folds=folds,
        **_summaries(np.asarray(labels),{k:np.asarray(p) for k,p in pooled.items()},"snapshot_xgb"))


def benchmark(x,y,names,t,available,*,rounds=160,threads=4,device="cpu"):
    x=np.asarray(x,dtype=float)
    y=np.asarray(y)
    if (y.shape!=(len(x),) or not np.isin(y,[0,1]).all()
        or min(rounds,threads)<1 or device not in ("cpu","cuda")):
        raise ValueError("invalid V17 benchmark settings")
    v,pnames,cnames,context=_matrices(x,names,t,y,available)
    return dict(path_features=list(pnames),context_features=list(cnames),
        context_audit=_context_audit(context,cnames),
        **_benchmark(v,y,rounds=rounds,threads=threads,device=device))


def run(root,*,rounds=160,threads=4,device="cpu"):
    from .live import load_default_bundle
    from .evaluate import _predict_bundle_candidate,_holdout_executor
    if min(rounds,threads)<1 or device not in ("cpu","cuda"):
        raise ValueError("invalid training settings")
    if device=="cuda":
        from xgboost import build_info
        if not build_info().get("USE_CUDA",False):
            raise ValueError("CUDA-enabled XGBoost required")
    root=Path(root).resolve()
    frozen=load_frozen(root/FILENAME)
    bundle=load_default_bundle(root)
    x,rows,n,names=load_sequences(root,frozen)
    names=list(names)
    x=x.astype(float)
    x[:,-1,:]=np.asarray([[r.features[k] for k in names] for r in rows])
    y=np.asarray([r.label_yes for r in rows])
    t=np.asarray([r.checkpoint_ts_ns for r in rows],dtype=np.int64)
    print("V17: verify explicit prior settlement timestamps",file=sys.stderr,flush=True)
    available,audit=settlement_availability(root,rows,frozen)
    print("V17: construct probability paths and exact lag context",file=sys.stderr,flush=True)
    v,pnames,cnames,context=_matrices(x,names,t,y,available)
    development=_benchmark({k:a[:n] for k,a in v.items()},y[:n],rounds=rounds,threads=threads,device=device)
    w=n//10
    enc=np.arange(n-3*w-4)
    tune=np.arange(n-3*w,n-2*w-4)
    c,g=split_calibration(np.arange(n-2*w,n))
    print("V17: final refit and incumbent replay",file=sys.stderr,flush=True)
    stage=_fit({k:a[:n] for k,a in v.items()},y[:n],enc,tune,c,g,
               rounds=rounds,threads=threads,device=device)
    tail=rows[n:]
    with _holdout_executor() as executor:
        q=np.asarray(_predict_bundle_candidate(bundle,tail,structural_executor=executor,gpu_backends={}))
    values=_score(stage,v,np.arange(n,len(y)),threads)
    values.update(incumbent=q,v5=np.asarray(replay_frozen(frozen,tail)))
    history=dict(**_summaries(y[n:],values,"incumbent"),scored_markets=len(tail),
        frozen_gate={k:gate_metrics(y[n:],values[k],th) for k,th in stage[2].items()},
        live_fusion_replayed=False,context_audit=_context_audit(context[n:],cnames))
    mask=np.asarray([r.checkpoint_ts_ns>bundle.boundaries.calibration_end_ts_ns for r in tail])
    if mask.any():
        history["after_incumbent_calibration"]=_summaries(y[n:][mask],{k:p[mask] for k,p in values.items()},"incumbent")
    return dict(status="HISTORICAL_RESEARCH_ONLY",promotion_allowed=False,production_changed=False,
        protected_lockbox_used=False,device=device,development_markets=n,checkpoints=list(CHECKPOINTS),
        path_feature_count=len(pnames),context_feature_count=len(cnames),
        path_features=list(pnames),context_features=list(cnames),settlement_audit=audit,
        development_context_audit=_context_audit(context[:n],cnames),
        development=development,final_selected=stage[3],final_tuning_brier=stage[4],
        final_training_devices=stage[5],reserved_history=history,
        saved_live_history=dict(status="NOT_REPLAYED",reason="Saved live evidence does not verify seven checkpoints or preceding-market receipt times"),
        dataset_sha256=frozen.metadata["dataset_sha256"],v5_sha256=frozen.metadata["sha256"],
        incumbent_sha256=bundle.bundle_sha256)


def main():
    from .config import BootstrapSettings
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--rounds",type=int,default=160)
    parser.add_argument("--threads",type=int,default=4)
    parser.add_argument("--device",choices=("cpu","cuda"),default="cpu")
    args=parser.parse_args()
    print(json.dumps(run(args.root,rounds=args.rounds,threads=args.threads,device=args.device),
                     indent=2,allow_nan=False))


if __name__=="__main__":
    main()
