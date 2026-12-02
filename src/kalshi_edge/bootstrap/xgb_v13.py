"""V13: opening-reference alignment and official-vs-proxy gap research."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import numpy as np

from .platonic import _logit,_metrics,research_folds
from .xgb_v4 import split_calibration,choose_gate,gate_metrics
from .xgb_v5 import FILENAME,load_frozen
from .xgb_v5_historical import replay_frozen
from .xgb_v8 import _summaries
from .xgb_v9 import load_targets
from .leakage import audit_feature_row,audit_dataset_rows

NS=1_000_000_000
SEED=73115


def _same_market(final,other,s):
    if (final.market_ticker!=other.market_ticker
        or (final.split_group_id or final.market_ticker)!=(other.split_group_id or other.market_ticker)
        or final.market_date!=other.market_date or final.label_yes!=other.label_yes
        or final.features["seconds_remaining"]!=480. or other.features["seconds_remaining"]!=float(s)
        or final.checkpoint_ts_ns+480*NS!=other.checkpoint_ts_ns+s*NS
        or final.features["strike"]!=other.features["strike"]
        or audit_feature_row(final) or audit_feature_row(other)):
        raise ValueError("reference checkpoint identity or timing mismatch")


def opening_basis(final,early):
    """Approximate opening-strike/Binance anchor discrepancy, not measured BRTI."""
    _same_market(final,early,840)
    f=early.features
    if f.get("btc_return_60s_available")!=1.:
        return 0.,0.
    p,ret,strike=f["btc_close"],f["btc_return_60s"],f["strike"]
    if not np.isfinite([p,ret,strike]).all() or min(p,strike)<=0 or ret<=-1:
        raise ValueError("invalid opening reference")
    anchor=p/(1+ret)
    return float(np.log(strike/anchor)*10000),1.


def reference_matrix(x,names,basis,available):
    from scipy.special import ndtr
    x=np.asarray(x,dtype=float)
    names=list(names)
    b,a=np.asarray(basis,dtype=float),np.asarray(available,dtype=float)
    if (x.ndim!=2 or x.shape[1]!=len(names) or b.shape!=(len(x),) or a.shape!=b.shape
        or len(set(names))!=len(names) or not np.isfinite(x).all()
        or not np.isfinite(b).all() or not np.isin(a,[0,1]).all()):
        raise ValueError("invalid reference feature data")
    close,strike,vol,mid,quote=(x[:,names.index(k)] for k in
        ("btc_close","strike","btc_realized_vol_60s","kalshi_mid","kalshi_quote_available"))
    if np.any((close<=0)|(strike<=0)|(vol<0)):
        raise ValueError("invalid reference prices or volatility")
    b=np.where(a==1,np.clip(b,-100,100),0.)
    scale=np.maximum(vol*np.sqrt(480)*10000,1.)
    raw=np.log(close/strike)*10000/scale
    corrected=raw+b/scale
    valid=(quote==1)&(mid>=0)&(mid<=1)
    q=np.where(valid,mid,.5)
    return np.column_stack((a,b,np.clip(raw,-20,20),np.clip(corrected,-20,20),
        np.clip(b/scale,-20,20),ndtr(raw),ndtr(corrected),valid.astype(float),
        _logit(q),q-ndtr(raw),q-ndtr(corrected),np.log1p(scale)))


def gap_targets(official,late):
    official,late=np.asarray(official,dtype=float),np.asarray(late,dtype=float)
    if (official.shape!=late.shape or np.isinf(official).any() or np.isinf(late).any()
        or np.any(official[np.isfinite(official)]<=0) or np.any(late[np.isfinite(late)]<=0)):
        raise ValueError("invalid continuous targets")
    return np.log(official/late)*10000


class _ConstantGap:
    def __init__(self,value,mode):
        self.value=float(value)
        self.mode=mode

    def predict(self,x):
        return np.full(len(x),self.value,dtype=float)


def _fit_gap(x,target,idx,threads):
    from sklearn.ensemble import HistGradientBoostingRegressor
    from threadpoolctl import threadpool_limits
    good=idx[np.isfinite(target[idx])]
    # Coverage is evaluated only inside this earlier fitting prefix.
    # Do not invent price labels or use future observations to fill gaps.
    if len(good)<50:
        return _ConstantGap(0.,"ZERO_INSUFFICIENT_PAIRS"),len(good)
    if len(good)<int(np.ceil(.65*len(idx))):
        return _ConstantGap(np.median(target[good]),"EARLIER_MEDIAN_SPARSE_PAIRS"),len(good)
    with threadpool_limits(limits=threads):
        model=HistGradientBoostingRegressor(loss="absolute_error",max_iter=60,
            learning_rate=.05,max_leaf_nodes=9,min_samples_leaf=30,l2_regularization=5.,
            early_stopping=False,random_state=SEED).fit(x[good],target[good])
    return model,len(good)


def _gap_predict(model,x,threads):
    from threadpoolctl import threadpool_limits
    with threadpool_limits(limits=threads):
        return np.clip(model.predict(x),-100,100)


def _gap_window(model,count,size):
    return dict(fit=size,pairs=count,coverage=count/size if size else 0.,
                mode=getattr(model,"mode","HIST_GRADIENT_BOOSTING"))


def _gap_features(a,p):
    # scale is the last column's log1p volatility scale in bps.
    return np.column_stack((a,p,np.clip(a[:,2]+p/np.expm1(a[:,-1]),-20,20)))


def _fit(x,y,a,target,enc,tune,cal,gate,*,rounds,threads,device):
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from xgboost import XGBClassifier,build_info
    if device=="cuda" and not build_info().get("USE_CUDA",False):
        raise ValueError("CUDA-enabled XGBoost required")
    params=dict(n_estimators=rounds,max_depth=4,learning_rate=.035,min_child_weight=20,
        reg_lambda=12.,subsample=.85,colsample_bytree=.85,tree_method="hist",
        n_jobs=threads,random_state=SEED,eval_metric="logloss",device=device)
    xa=np.column_stack((x,a))
    # Generate strictly earlier-fitted auxiliary gap predictions for the binary
    # classifier. Warmup is excluded; four-market embargo between each block.
    edges=np.linspace(len(enc)//3,len(enc),4,dtype=int)
    oof=[]
    ids=[]
    gap_windows=[]
    for lo,hi in zip(edges[:-1],edges[1:]):
        prefix=enc[:lo-4]
        model,count=_fit_gap(xa,target,prefix,threads)
        gap_windows.append(_gap_window(model,count,len(prefix)))
        idx=enc[lo:hi]
        oof.extend(_gap_predict(model,xa[idx],threads))
        ids.extend(idx)
    ids=np.asarray(ids,dtype=int)
    gm,count=_fit_gap(xa,target,enc,threads)
    gap_windows.append(_gap_window(gm,count,len(enc)))
    print("V13: gap fitting windows "+json.dumps(gap_windows),file=sys.stderr,flush=True)
    g=_gap_predict(gm,xa,threads)
    # No realized target enters inference. Replace only OOF training positions.
    g[ids]=np.asarray(oof)
    matrices={"binary_xgb":x,"reference_xgb":xa,"reference_proxy":a,
        "learned_gap_xgb":np.column_stack((x,_gap_features(a,g)))}
    models={}
    trials={}
    calibrators={}
    thresholds={}
    for k,mat in matrices.items():
        if k=="reference_proxy":
            model=make_pipeline(StandardScaler(),LogisticRegression(C=.1,max_iter=500))
        else:
            model=XGBClassifier(**params)
        fit_ids=ids if k=="learned_gap_xgb" else enc
        model.fit(mat[fit_ids],y[fit_ids])
        if k!="reference_proxy":
            actual=json.loads(model.get_booster().save_config())["learner"]["generic_param"]["device"]
            if device=="cuda" and not actual.startswith("cuda"):
                raise ValueError("XGBoost silently fell back to CPU")
        models[k]=model
        p=model.predict_proba(mat[tune])[:,1]
        trials[k]=float(np.mean((p-y[tune])**2))
        c=model.predict_proba(mat[cal])[:,1]
        lr=LogisticRegression(max_iter=500).fit(_logit(c).reshape(-1,1),y[cal])
        calibrators[k]=lr
        q=lr.predict_proba(_logit(model.predict_proba(mat[gate])[:,1]).reshape(-1,1))[:,1]
        thresholds[k]=choose_gate(y[gate],q)["threshold"]
    selected=min(trials,key=lambda k:(trials[k],k!="binary_xgb",k))
    thresholds["tuned_reference"]=thresholds[selected]
    return gm,models,calibrators,thresholds,selected,trials,count,len(ids),gap_windows


def _score(stage,x,a,threads):
    gm,models,calibrators,_,selected,_,_,_,_=stage
    xa=np.column_stack((x,a))
    p=_gap_predict(gm,xa,threads)
    matrices={"binary_xgb":x,"reference_xgb":xa,"reference_proxy":a,
        "learned_gap_xgb":np.column_stack((x,_gap_features(a,p)))}
    values={k:calibrators[k].predict_proba(_logit(model.predict_proba(matrices[k])[:,1]).reshape(-1,1))[:,1]
            for k,model in models.items()}
    values["tuned_reference"]=values[selected]
    return values,p


def _gap_metrics(target,p):
    good=np.isfinite(target)
    if not good.any():
        return {"n":0}
    y=target[good]
    return dict(n=int(good.sum()),median_bps=float(np.median(y)),
        median_abs_bps=float(np.median(np.abs(y))),zero_mae_bps=float(np.mean(np.abs(y))),
        predicted_gap_mae_bps=float(np.mean(np.abs(y-p[good]))),
        p95_abs_bps=float(np.quantile(np.abs(y),.95)))


def benchmark(x,y,names,basis,available,official,late,*,rounds=160,threads=4,device="cpu"):
    x,y=np.asarray(x,dtype=float),np.asarray(y)
    a=reference_matrix(x,names,basis,available)
    target=gap_targets(official,late)
    if y.shape!=(len(x),) or target.shape!=y.shape or not np.isin(y,[0,1]).all():
        raise ValueError("invalid benchmark outcomes")
    if min(rounds,threads)<1 or device not in ("cpu","cuda"):
        raise ValueError("invalid benchmark settings")
    pooled={}
    labels=[]
    gaps=[]
    actual=[]
    folds=[]
    for enc,tune,cal,val in research_folds(len(y)):
        c,g=split_calibration(cal)
        print(f"V13: fold {len(folds)+1}/3",file=sys.stderr,flush=True)
        stage=_fit(x,y,a,target,enc,tune,c,g,rounds=rounds,threads=threads,device=device)
        values,p=_score(stage,x[val],a[val],threads)
        for k,v in values.items():
            pooled.setdefault(k,[]).extend(v)
        labels.extend(y[val])
        gaps.extend(p)
        actual.extend(target[val])
        folds.append(dict(fit=len(enc),gap_fit=stage[6],learned_gap_binary_fit=stage[7],gap_windows=stage[8],
            tuning=len(tune),calibration=len(c),gate=len(g),validation=len(val),
            selected=stage[4],tuning_brier=stage[5],thresholds=stage[3],
            metrics={k:_metrics(y[val],p) for k,p in values.items()},
            gate_metrics={k:gate_metrics(y[val],p,stage[3][k]) for k,p in values.items()},
            gap_diagnostics=_gap_metrics(target[val],p)))
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,
        evaluated_markets=len(labels),folds=folds,gap_diagnostics=_gap_metrics(np.asarray(actual),np.asarray(gaps)),
        **_summaries(np.asarray(labels),{k:np.asarray(v) for k,v in pooled.items()},"binary_xgb"))


def component_ablation(parts,weights):
    active={k:float(w) for k,w in weights.items() if w>0}
    if not active or not set(active).issubset(parts) or not np.isclose(sum(active.values()),1.):
        raise ValueError("invalid active incumbent components")
    values={k:np.asarray(parts[k],dtype=float) for k in active}
    if len({v.shape for v in values.values()})!=1 or any(
        v.ndim!=1 or not np.isfinite(v).all() or np.any((v<0)|(v>1)) for v in values.values()):
        raise ValueError("invalid incumbent component probabilities")
    raw=sum(active[k]*v for k,v in values.items())
    result={"full_raw":raw}
    for k,w in active.items():
        if 1-w>1e-10:
            result["drop_"+k]=np.clip(sum(active[j]*v for j,v in values.items() if j!=k)/(1-w),0,1)
    return result


def incumbent_attribution(bundle,rows):
    from .evaluate import _verified_pipeline,_holdout_executor,_holdout_gpu_backend
    from .training import _matrix,_kalshi_prior,_predict_classifier,_structural_scores
    pipeline=_verified_pipeline(bundle)
    x=_matrix(rows,pipeline.outcome_feature_names)
    prior=_kalshi_prior
    parts={"kalshi_prior":np.asarray([prior(r) for r in rows]),
           "historical_ml":np.asarray(_predict_classifier(pipeline.outcome_model,x))}
    parts["residual_corrected"]=np.asarray(pipeline.residual_model.predict(x,parts["kalshi_prior"].tolist()))
    parts["logistic"]=np.asarray(_predict_classifier(pipeline.logistic_model,x))
    weights=pipeline.stacker.weights
    if weights.get("structural",0)>0:
        with _holdout_executor() as executor:
            backend=_holdout_gpu_backend(bundle,pipeline,rows,{},candidate_only=True)
            parts["structural"]=np.asarray(_structural_scores(pipeline.structural_model,rows,executor=executor,gpu_backend=backend))
    raw=component_ablation(parts,weights)
    # Preserve the actual stacker/calibrator/overlay for the full candidate.
    full=pipeline.stacker.predict({k:parts[k].tolist() for k,w in weights.items() if w>0})
    if not np.allclose(full,raw["full_raw"],atol=1e-10):
        raise ValueError("incumbent stacker parity failure")
    overlay=getattr(pipeline,"volatility_overlay",None)
    def finish(p):
        out=pipeline.calibrator.predict(list(p))
        return np.asarray(out if overlay is None else [overlay.predict(v,r.features) for v,r in zip(out,rows)])
    candidate=finish(full)
    outputs={"incumbent":candidate,**{"component_"+k:v for k,v in parts.items()},
             "incumbent_without_overlay":np.asarray(pipeline.calibrator.predict(full))}
    outputs.update({"incumbent_"+k:finish(v) for k,v in raw.items() if k!="full_raw"})
    return outputs,dict(weights=weights,overlay_active=overlay is not None,
        structural_scored="structural" in parts,
        ablations_retrained=False,calibration_reused=True)


def load_reference(root,frozen):
    import pyarrow.parquet as pq
    from .training import _verified_dataset_metadata,_table_to_rows
    rows,n,names,official,audit=load_targets(root,frozen,official_only=True)
    path,_,_,schema,hashes=_verified_dataset_metadata(root)
    if tuple(names)!=tuple(schema) or hashes["derived/features.parquet"]!=frozen.metadata["dataset_sha256"]:
        raise ValueError("reference schema mismatch")
    tickers=[r.market_ticker for r in rows]
    cols=["market_ticker","market_date","split_group_id","checkpoint_ts_ns","label_yes",*names]
    cols.extend(k for k in pq.read_schema(path).names if k.startswith("source_ts__"))
    def read(s):
        # Limit reads to already-verified consumed tickers, not fresh lockbox labels.
        table=pq.read_table(path,columns=cols,filters=[("market_ticker","in",tickers),
            ("seconds_remaining","=",float(s))])
        rr=_table_to_rows(table,names)
        if not audit_dataset_rows(rr).passed or len({r.market_ticker for r in rr})!=len(rr):
            raise ValueError("reference checkpoint audit failed")
        return {r.market_ticker:r for r in rr}
    print("V13: verifying opening anchors and late target proxies",file=sys.stderr,flush=True)
    early=read(840)
    late_rows=read(10)
    b=np.zeros(len(rows))
    a=np.zeros(len(rows))
    late=np.full(len(rows),np.nan)
    for i,r in enumerate(rows):
        if r.market_ticker in early:
            b[i],a[i]=opening_basis(r,early[r.market_ticker])
        if r.market_ticker in late_rows:
            q=late_rows[r.market_ticker]
            _same_market(r,q,10)
            if q.features["btc_close"]>0:
                late[i]=q.features["btc_close"]
    audit.update(opening_anchor_count=int(a.sum()),late_proxy_count=int(np.isfinite(late).sum()),
                 synchronized_brti_verified=False,opening_anchor_is_proxy=True,
                 late_gap_confounds_reference_and_timing=True)
    return rows,n,names,official,late,b,a,audit


def error_attribution(y,values,a,basis,available):
    # Fixed regimes; descriptive only, not used to select or fit candidates.
    q=values["incumbent"]
    p=values["binary_xgb"]
    masks={"near_strike":np.abs(a[:,2])<=.5,"far_strike":np.abs(a[:,2])>=1.5,
           "opening_gap_large":(available==1)&(np.abs(basis)>=5),
           "opening_gap_small":(available==1)&(np.abs(basis)<5),
           "opening_gap_missing":available==0,
           "model_disagreement":(p>=.5)!=(q>=.5),
           "incumbent_above":q>=.5,"incumbent_below":q<.5,
           "low_volatility_scale":np.expm1(a[:,-1])<=5,
           "high_volatility_scale":np.expm1(a[:,-1])>=15}
    return {k:dict(n=int(m.sum()),metrics={name:_metrics(y[m],v[m]) for name,v in values.items()})
            if m.any() else {"n":0} for k,m in masks.items()}


def run(root,*,rounds=160,threads=4,device="cpu"):
    from .live import load_default_bundle
    if min(rounds,threads)<1 or device not in ("cpu","cuda"):
        raise ValueError("invalid training settings")
    if device=="cuda":
        from xgboost import build_info
        if not build_info().get("USE_CUDA",False):
            raise ValueError("CUDA-enabled XGBoost required")
    root=Path(root).resolve()
    frozen=load_frozen(root/FILENAME)
    bundle=load_default_bundle(root)
    rows,n,names,official,late,b,available,audit=load_reference(root,frozen)
    x=np.asarray([[r.features[k] for k in names] for r in rows])
    y=np.asarray([r.label_yes for r in rows])
    a=reference_matrix(x,names,b,available)
    target=gap_targets(official,late)
    development=benchmark(x[:n],y[:n],names,b[:n],available[:n],official[:n],late[:n],
                          rounds=rounds,threads=threads,device=device)
    w=n//10
    enc=np.arange(n-3*w-4)
    tune=np.arange(n-3*w,n-2*w-4)
    c,g=split_calibration(np.arange(n-2*w,n))
    print("V13: final reference model fit",file=sys.stderr,flush=True)
    stage=_fit(x[:n],y[:n],a[:n],target[:n],enc,tune,c,g,rounds=rounds,threads=threads,device=device)
    values,p=_score(stage,x[n:],a[n:],threads)
    tail=rows[n:]
    print("V13: incumbent component attribution on reserved history",file=sys.stderr,flush=True)
    parts,info=incumbent_attribution(bundle,tail)
    values.update(incumbent=parts["incumbent"],v5=replay_frozen(frozen,tail))
    historical=dict(**_summaries(y[n:],values,"incumbent"),scored_markets=len(tail),
        frozen_gate={k:gate_metrics(y[n:],values[k],t) for k,t in stage[3].items()},
        gap_diagnostics=_gap_metrics(target[n:],p),live_fusion_replayed=False,
        error_attribution=error_attribution(y[n:],values,a[n:],b[n:],available[n:]),
        component_attribution=dict(info,**_summaries(y[n:],parts,"incumbent")))
    mask=np.asarray([r.checkpoint_ts_ns>bundle.boundaries.calibration_end_ts_ns for r in tail])
    if mask.any():
        historical["after_incumbent_calibration"]=_summaries(y[n:][mask],{k:v[mask] for k,v in values.items()},"incumbent")
        historical["component_after_incumbent_calibration"]=_summaries(y[n:][mask],{k:v[mask] for k,v in parts.items()},"incumbent")
    return dict(status="HISTORICAL_RESEARCH_ONLY",promotion_allowed=False,production_changed=False,
        protected_lockbox_used=False,device=device,development_markets=n,reference_audit=audit,
        development=development,final_selected=stage[4],final_tuning_brier=stage[5],final_gap_windows=stage[8],
        reserved_history=historical,saved_live_history={"status":"NOT_REPLAYED","reason":"No verified opening anchor in saved 480s evidence"},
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
