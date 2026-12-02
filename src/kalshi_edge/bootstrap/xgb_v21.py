"""V21: adaptive settlement-reference proxies and bounded probability corrections."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import numpy as np

from .platonic import _logit,_metrics,research_folds
from .platonic_v3 import OffsetCorrection
from .xgb_v4 import split_calibration,choose_gate,gate_metrics
from .xgb_v5 import FILENAME,load_frozen
from .xgb_v5_historical import replay_frozen
from .xgb_v8 import _summaries
from .xgb_v12 import load_rows
from .xgb_v14 import _tune_split
from .xgb_v15 import _Model,_Tree
from .xgb_v18 import ArchiveCache,archive_requests
from .xgb_v20 import PageCache

NS=1_000_000_000
STEP=300*NS
RELEASE=NS
MAX_ADJUSTMENT_BPS=25.
WEIGHTS=np.linspace(0.,1.,21)
CORRECTIONS=("equal","global","regime","anchored")


def _close(series,ts):
    t,a=series
    j=int(np.searchsorted(t,ts))
    if j>=len(t) or int(t[j])!=int(ts):
        return None
    price=float(a[j,3])
    if not np.isfinite(price) or price<=0:
        raise ValueError("invalid verified close price")
    return price


def synchronized_reference(coinbase,bitstamp,spot,cutoff,strike):
    """Opening strike proxy errors + same-completion USD/USDT basis.

    Candle closes approximate trade prices, not the official BRTI average.
    The 480s checkpoint is 420s after the scheduled 15m market opening.
    """
    if not np.isfinite(strike) or strike<=0:
        raise ValueError("invalid strike")
    opening=int(cutoff)-420*NS
    current=((int(cutoff)-RELEASE)//STEP)*STEP
    if opening%STEP or current<=opening:
        # Do not infer an opening timestamp from an off-grid contract.
        return np.zeros(5)
    co=_close(coinbase,opening)
    bo=_close(bitstamp,opening)
    cc=_close(coinbase,current)
    bc=_close(bitstamp,current)
    sc=_close(spot,current)
    if any(v is None for v in (co,bo,cc,bc,sc)):
        return np.zeros(5)
    return np.array([np.log(co/strike)*10000,np.log(bo/strike)*10000,
                     np.log(cc/sc)*10000,np.log(bc/sc)*10000,1.])


def _validate(a,vol):
    a,vol=np.asarray(a,dtype=float),np.asarray(vol,dtype=float)
    if (a.ndim!=2 or a.shape[1]!=5 or vol.shape!=(len(a),) or not len(a)
        or not np.isfinite(a).all() or not np.isfinite(vol).all()
        or np.any(vol<0) or not np.isin(a[:,4],[0,1]).all()):
        raise ValueError("invalid reference rows or volatility")
    return a,vol


def _weight_fit(a,fixed=None):
    valid=a[:,4]==1
    x=a[valid,:2]
    if len(x)<50:
        raise ValueError("insufficient valid opening anchors")
    choices=WEIGHTS if fixed is None else (float(fixed),)
    best=None
    for w in choices:
        error=w*x[:,0]+(1-w)*x[:,1]
        bias=float(np.median(error))
        loss=float(np.mean(np.abs(error-bias)))
        # Prefer equal weights on exact ties, then smaller Coinbase weight.
        score=(loss,abs(float(w)-.5),float(w))
        if best is None or score<best[0]:
            best=(score,float(w),bias)
    _,w,bias=best
    return dict(coinbase_weight=w,bitstamp_weight=1-w,opening_bias_bps=bias,
                fit_anchors=len(x),centered_opening_mae_bps=best[0][0])


def fit_reference(a,vol):
    """Fit weights and opening bias on earlier opening anchors only."""
    a,vol=_validate(a,vol)
    good=a[:,4]==1
    if good.sum()<50:
        raise ValueError("too few reference anchors")
    boundary=float(np.median(vol[good]))
    global_fit=_weight_fit(a)
    result=dict(equal=_weight_fit(a,.5),global_=global_fit,volatility_boundary=boundary)
    result["global"]=result.pop("global_")
    for k,mask in (("low",vol<=boundary),("high",vol>boundary)):
        local=a[mask]
        if np.sum(local[:,4]==1)<150:
            result[k]=dict(global_fit,local_anchors=int(np.sum(local[:,4]==1)),fallback=True)
            continue
        candidate=_weight_fit(local)
        w=.5*candidate["coinbase_weight"]+.5*global_fit["coinbase_weight"]
        # Reestimate bias for the shrunk weight, using only its fit regime.
        result[k]=dict(_weight_fit(local,w),local_anchors=int(np.sum(local[:,4]==1)),fallback=False)
    return result


def reference_adjustments(stage,a,vol):
    a,vol=_validate(a,vol)
    valid=a[:,4]==1
    def adjust(info):
        w=info["coinbase_weight"]
        bias=info["opening_bias_bps"]
        current=w*a[:,2]+(1-w)*a[:,3]
        opening=w*a[:,0]+(1-w)*a[:,1]
        return current-bias,current-.5*(bias+opening)
    equal,_=adjust(stage["equal"])
    glob,anchor=adjust(stage["global"])
    low,_=adjust(stage["low"])
    high,_=adjust(stage["high"])
    regime=np.where(vol<=stage["volatility_boundary"],low,high)
    return {k:np.where(valid,np.clip(v,-MAX_ADJUSTMENT_BPS,MAX_ADJUSTMENT_BPS),0.)
            for k,v in (("equal",equal),("global",glob),("regime",regime),("anchored",anchor))}


def correction_matrix(raw,scale,adjustment,valid):
    raw,scale,adjustment,valid=(np.asarray(v,dtype=float) for v in (raw,scale,adjustment,valid))
    if (raw.ndim!=1 or any(v.shape!=raw.shape for v in (scale,adjustment,valid))
        or not all(np.isfinite(v).all() for v in (raw,scale,adjustment,valid))
        or np.any(scale<=0) or not np.isin(valid,[0,1]).all()):
        raise ValueError("invalid residual correction inputs")
    z=np.clip(raw/scale,-20,20)
    delta=np.clip(adjustment/scale,-5,5)
    # A small interpretable feature set; no raw outcome or target encoding.
    return valid[:,None]*np.column_stack((adjustment,delta,delta*np.exp(-np.abs(z)),
                   delta*np.clip(z,-3,3)))


def _raw(stage,x,raw,scale,a):
    from scipy.special import ndtr
    base,tree,ref,heads=stage
    p=base.predict(x)
    out=dict(incumbent_refit=p,snapshot_xgb=tree.predict(x))
    changes=reference_adjustments(ref,a,scale)
    valid=a[:,4]==1
    for k,v in changes.items():
        correction=heads[k].predict(p,correction_matrix(raw,scale,v,a[:,4]))
        out[k+"_residual"]=np.where(valid,correction,p)
    out["reference_structural"]=np.clip(ndtr((raw+changes["regime"])/scale),1e-7,1-1e-7)
    return out


def _fit(x,y,cols,raw,scale,a,enc,tune,cal,gate,*,rounds,threads,device):
    from sklearn.linear_model import LogisticRegression
    from threadpoolctl import threadpool_limits
    fit_meta,select=_tune_split(tune)
    with threadpool_limits(limits=threads):
        base=_Model(cols,.1).fit(x[enc],y[enc],np.ones(len(enc)))
        tree=_Tree(tuple(range(x.shape[1])),rounds,threads,device).fit(x[enc],y[enc])
        ref=fit_reference(a[enc],scale[enc])
        changes=reference_adjustments(ref,a[fit_meta],scale[fit_meta])
        p=base.predict(x[fit_meta])
        heads={k:OffsetCorrection.fit(p,correction_matrix(raw[fit_meta],scale[fit_meta],v,a[fit_meta,4]),y[fit_meta])
               for k,v in changes.items()}
        models=(base,tree,ref,heads)
        score=lambda idx:_raw(models,x[idx],raw[idx],scale[idx],a[idx])
        selected_values=score(select)
        trials={k:float(np.mean((p-y[select])**2)) for k,p in selected_values.items()}
        selected=min(trials,key=lambda k:(trials[k],k!="incumbent_refit",k))
        calibrators={}
        for k,p in score(cal).items():
            lr=LogisticRegression(max_iter=500).fit(_logit(p).reshape(-1,1),y[cal])
            calibrators[k]=lr
        values={k:calibrators[k].predict_proba(_logit(p).reshape(-1,1))[:,1] for k,p in score(gate).items()}
        thresholds={k:choose_gate(y[gate],p)["threshold"] for k,p in values.items()}
        thresholds["tuned"]=thresholds[selected]
    info=dict(reference_fit=ref,base_fit=len(enc),residual_fit=len(fit_meta),selection=len(select),
        calibration=len(cal),gate=len(gate),selected=selected,tuning_brier=trials,
        residual_converged={k:bool(m.converged) for k,m in heads.items()},
        xgb_training_device=tree.actual,thresholds=thresholds)
    return models,calibrators,thresholds,selected,info


def _score(stage,x,raw,scale,a,threads):
    from threadpoolctl import threadpool_limits
    models,calibrators,_,selected,_=stage
    with threadpool_limits(limits=threads):
        values={k:calibrators[k].predict_proba(_logit(p).reshape(-1,1))[:,1]
                for k,p in _raw(models,x,raw,scale,a).items()}
    values["tuned"]=values[selected]
    return values


def _inputs(x,y,cols,raw,scale,a,rounds,threads,device):
    x,y,raw,scale=(np.asarray(v,dtype=float) for v in (x,y,raw,scale))
    a,scale=_validate(a,scale)
    cols=tuple(cols)
    if (x.ndim!=2 or len(x)!=len(a) or y.shape!=(len(x),) or raw.shape!=y.shape
        or not all(np.isfinite(v).all() for v in (x,raw,scale)) or not np.isin(y,[0,1]).all()
        or np.any(scale<=0) or not cols or len(set(cols))!=len(cols)
        or min(cols)<0 or max(cols)>=x.shape[1] or min(rounds,threads)<1 or device not in ("cpu","cuda")):
        raise ValueError("invalid V21 benchmark settings")
    return x,y.astype(int),cols,raw,scale,a


def benchmark(x,y,cols,raw,scale,a,*,rounds=160,threads=4,device="cpu"):
    x,y,cols,raw,scale,a=_inputs(x,y,cols,raw,scale,a,rounds,threads,device)
    pooled={}
    labels=[]
    folds=[]
    for enc,tune,cal,val in research_folds(len(y)):
        c,g=split_calibration(cal)
        print(f"V21: fold {len(folds)+1}/3",file=sys.stderr,flush=True)
        stage=_fit(x,y,cols,raw,scale,a,enc,tune,c,g,rounds=rounds,threads=threads,device=device)
        values=_score(stage,x[val],raw[val],scale[val],a[val],threads)
        for k,p in values.items():
            pooled.setdefault(k,[]).extend(p)
        labels.extend(y[val])
        folds.append(dict(validation=len(val),**stage[4],
            metrics={k:_metrics(y[val],p) for k,p in values.items()},
            gate_metrics={k:gate_metrics(y[val],p,stage[2][k]) for k,p in values.items()}))
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,
        evaluated_markets=len(labels),folds=folds,
        **_summaries(np.asarray(labels),{k:np.asarray(v) for k,v in pooled.items()},"incumbent_refit"))


def load_reference(root,rows):
    t=np.asarray([r.checkpoint_ts_ns for r in rows],dtype=np.int64)
    usd=PageCache(root/"research/480_xgb_v20/pages",offline=True)
    cb=usd.series("coinbase",t)
    bs=usd.series("bitstamp",t)
    spot_cache=ArchiveCache(root/"research/480_xgb_v18/archives",offline=True)
    spot=spot_cache.series("spot",archive_requests(t))
    a=np.asarray([synchronized_reference(cb,bs,spot,r.checkpoint_ts_ns,r.features["strike"]) for r in rows])
    return a,dict(usd_pages=usd.pages,spot_archives=spot_cache.files,
        coinbase_bars=len(cb[0]),bitstamp_bars=len(bs[0]),spot_minutes=len(spot[0]),
        valid_anchors=int(a[:,4].sum()),network_requests=usd.requests+spot_cache.requests,
        actual_network_receipt_verified=False,reference_resolution_seconds=300)


def _reference_diagnostic(stage,a,scale):
    ref=stage[0][2]
    valid=a[:,4]==1
    if not valid.any():
        return dict(valid_anchors=0)
    aa=a[valid]
    vv=scale[valid]
    out=dict(valid_anchors=len(aa),coinbase_mae_bps=float(np.mean(np.abs(aa[:,0]))),
             bitstamp_mae_bps=float(np.mean(np.abs(aa[:,1]))))
    for name in ("equal","global","regime"):
        if name=="regime":
            low=ref["low"]
            high=ref["high"]
            m=vv<=ref["volatility_boundary"]
            w=np.where(m,low["coinbase_weight"],high["coinbase_weight"])
            bias=np.where(m,low["opening_bias_bps"],high["opening_bias_bps"])
        else:
            w=ref[name]["coinbase_weight"]
            bias=ref[name]["opening_bias_bps"]
        errors=w*aa[:,0]+(1-w)*aa[:,1]
        out[name+"_opening_mae_bps"]=float(np.abs(errors).mean())
        out[name+"_bias_corrected_opening_mae_bps"]=float(np.abs(errors-bias).mean())
    return out


def run(root,*,rounds=160,threads=4,device="cpu"):
    from .live import load_default_bundle
    from .evaluate import _predict_bundle_candidate,_holdout_executor,_verified_pipeline
    if min(rounds,threads)<1 or device not in ("cpu","cuda"):
        raise ValueError("invalid training settings")
    if device=="cuda":
        from xgboost import build_info
        if not build_info().get("USE_CUDA",False):
            raise ValueError("CUDA-enabled XGBoost required")
    root=Path(root).resolve()
    frozen=load_frozen(root/FILENAME)
    bundle=load_default_bundle(root)
    pipeline=_verified_pipeline(bundle)
    rows,n,names,_=load_rows(root,frozen)
    names=list(names)
    if pipeline.outcome_model_name!="logistic" or not set(pipeline.outcome_feature_names).issubset(names):
        raise ValueError("expected compatible incumbent logistic feature schema")
    cols=tuple(names.index(k) for k in pipeline.outcome_feature_names)
    x=np.asarray([[r.features[k] for k in names] for r in rows])
    y=np.asarray([r.label_yes for r in rows])
    price=x[:,names.index("btc_close")]
    strike=x[:,names.index("strike")]
    vol=x[:,names.index("btc_realized_vol_60s")]
    if np.any(price<=0) or np.any(strike<=0) or np.any(vol<0):
        raise ValueError("invalid BTC price or realized volatility")
    raw=np.log(price/strike)*10000
    scale=np.maximum(vol*np.sqrt(480.)*10000,1.)
    print("V21: reuse verified V18/V20 caches offline",file=sys.stderr,flush=True)
    a,audit=load_reference(root,rows)
    audit["development_coverage"]=float(a[:n,4].mean())
    audit["reserved_coverage"]=float(a[n:,4].mean())
    if min(audit["development_coverage"],audit["reserved_coverage"])<.95:
        raise ValueError("synchronized reference coverage below 95%; no benchmark")
    development=benchmark(x[:n],y[:n],cols,raw[:n],scale[:n],a[:n],rounds=rounds,threads=threads,device=device)
    w=n//10
    enc=np.arange(n-3*w-4)
    tune=np.arange(n-3*w,n-2*w-4)
    c,g=split_calibration(np.arange(n-2*w,n))
    print("V21: final refit and actual incumbent replay",file=sys.stderr,flush=True)
    stage=_fit(x[:n],y[:n],cols,raw[:n],scale[:n],a[:n],enc,tune,c,g,rounds=rounds,threads=threads,device=device)
    tail=rows[n:]
    with _holdout_executor() as executor:
        q=np.asarray(_predict_bundle_candidate(bundle,tail,structural_executor=executor,gpu_backends={}))
    values=_score(stage,x[n:],raw[n:],scale[n:],a[n:],threads)
    values.update(incumbent=q,v5=np.asarray(replay_frozen(frozen,tail)))
    history=dict(**_summaries(y[n:],values,"incumbent"),scored_markets=len(tail),
        frozen_gate={k:gate_metrics(y[n:],values[k],th) for k,th in stage[2].items()},
        live_fusion_replayed=False,opening_reference_diagnostic=_reference_diagnostic(stage,a[n:],scale[n:]))
    mask=np.asarray([r.checkpoint_ts_ns>bundle.boundaries.calibration_end_ts_ns for r in tail])
    if mask.any():
        history["after_incumbent_calibration"]=_summaries(y[n:][mask],{k:p[mask] for k,p in values.items()},"incumbent")
    return dict(status="HISTORICAL_RESEARCH_ONLY",promotion_allowed=False,production_changed=False,
        protected_lockbox_used=False,device=device,development_markets=n,archive_audit=audit,
        incumbent_schema_retrospective=True,actual_incumbent_residual_fit=False,
        actual_brti_reconstruction=False,max_adjustment_bps=MAX_ADJUSTMENT_BPS,
        development=development,final_fit=stage[4],reserved_history=history,
        saved_live_history=dict(status="NOT_REPLAYED",reason="No verified live synchronized USD basis receipts"),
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
    print(json.dumps(run(args.root,rounds=args.rounds,threads=args.threads,device=args.device),indent=2,allow_nan=False))


if __name__=="__main__":
    main()
