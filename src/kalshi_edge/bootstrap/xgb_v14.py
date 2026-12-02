"""V14: improve incumbent-style linear probability models without live changes."""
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
from .xgb_v6 import load_saved_pairs
from .xgb_v8 import _summaries
from .xgb_v11 import CHECKPOINTS,load_sequences

SEED=73115
C_GRID=(.01,.1,1.,10.)
SPLINE_NAMES=("btc_normalized_distance","btc_distance_bps","btc_realized_vol_60s",
              "btc_return_60s","btc_taker_buy_imbalance_60s","kalshi_mid")
COMPONENTS=("tuned_logistic","multi_checkpoint_logistic","additive_logistic","binary_xgb","market_prior")
NEAR=.5


def market_training_rows(x,y,idx,*,multi):
    x=np.asarray(x,dtype=float)
    y=np.asarray(y)
    idx=np.asarray(idx,dtype=int)
    if (x.ndim!=3 or x.shape[1]!=len(CHECKPOINTS) or y.shape!=(len(x),)
        or not np.isin(y,[0,1]).all() or not np.isfinite(x).all()
        or idx.ndim!=1 or not len(idx) or np.any(idx<0) or np.any(idx>=len(x))
        or len(np.unique(idx))!=len(idx)):
        raise ValueError("invalid market training partition")
    if not multi:
        return x[idx,-1],y[idx],np.ones(len(idx))
    steps=x.shape[1]
    return x[idx].reshape(-1,x.shape[2]),np.repeat(y[idx],steps),np.full(len(idx)*steps,1./steps)


def _weights_input(y,p):
    y,p=np.asarray(y,dtype=float),np.asarray(p,dtype=float)
    if (p.ndim!=2 or y.shape!=(len(p),) or not len(y) or p.shape[1]<1
        or not np.isin(y,[0,1]).all() or not np.isfinite(p).all()
        or np.any((p<0)|(p>1))):
        raise ValueError("invalid paired probability matrix")
    return y,p


def fit_weights(y,p):
    """Convex probability ensemble optimized for earlier-window Brier loss."""
    from scipy.optimize import minimize
    y,p=_weights_input(y,p)
    k=p.shape[1]
    if k==1:
        return np.ones(1)
    def objective(w):
        err=p@w-y
        return float(np.mean(err*err)),2*p.T@err/len(y)
    result=minimize(objective,np.full(k,1./k),jac=True,method="SLSQP",
                    bounds=[(0.,1.)]*k,
                    constraints=[dict(type="eq",fun=lambda w:w.sum()-1.,jac=lambda w:np.ones(k))],
                    options=dict(maxiter=200,ftol=1e-12))
    if not result.success or not np.isfinite(result.x).all() or abs(result.x.sum()-1.)>1e-6:
        raise ValueError("convex ensemble optimization failed")
    w=np.clip(result.x,0,1)
    return w/w.sum()


def regime_weights(y,p,z,global_weights,*,minimum=150):
    """Near/far-strike weights, shrunk halfway toward global weights."""
    y,p=_weights_input(y,p)
    z=np.asarray(z,dtype=float)
    w=np.asarray(global_weights,dtype=float)
    if (z.shape!=y.shape or not np.isfinite(z).all() or minimum<1
        or w.shape!=(p.shape[1],) or np.any(w<0) or not np.isclose(w.sum(),1.)):
        raise ValueError("invalid regime inputs")
    out=[]
    for mask in (np.abs(z)<=NEAR,np.abs(z)>NEAR):
        local=fit_weights(y[mask],p[mask]) if mask.sum()>=minimum and len(np.unique(y[mask]))==2 else w
        out.append(.5*local+.5*w)
    return np.asarray(out)


def blend(p,z,weights):
    p,z,w=np.asarray(p,dtype=float),np.asarray(z,dtype=float),np.asarray(weights,dtype=float)
    if (p.ndim!=2 or z.shape!=(len(p),) or w.shape!=(2,p.shape[1])
        or not np.isfinite(p).all() or not np.isfinite(z).all()
        or not np.isfinite(w).all() or np.any((p<0)|(p>1))
        or np.any(w<0) or not np.allclose(w.sum(axis=1),1.)):
        raise ValueError("invalid regime ensemble")
    return np.clip(np.sum(p*w[(np.abs(z)>NEAR).astype(int)],axis=1),0,1)


def _prior(x,names):
    ix={k:i for i,k in enumerate(names)}
    q=x[:,ix["kalshi_mid"]]
    trade=x[:,ix["kalshi_last_trade_yes"]]
    has_q=(x[:,ix["kalshi_quote_available"]]>0)&(q>=0)&(q<=1)
    has_t=(x[:,ix["kalshi_trade_available"]]>0)&(trade>=0)&(trade<=1)
    return np.where(has_q,q,np.where(has_t,trade,.5))


class _Logistic:
    def __init__(self,c,cols=()):
        self.c=c
        self.cols=tuple(cols)

    def fit(self,x,y,weights):
        from sklearn.preprocessing import StandardScaler,SplineTransformer
        from sklearn.linear_model import LogisticRegression
        self.scaler=StandardScaler().fit(x,sample_weight=weights)
        a=self.scaler.transform(x)
        if self.cols:
            # Fixed knots in fitting-standardized coordinates avoid duplicate
            # quantile knots for constant/sparse input features.
            self.spline=SplineTransformer(knots=np.tile(np.array([-2.,-1.,0.,1.,2.])[:,None],
                (1,len(self.cols))),degree=2,include_bias=False,extrapolation="constant")
            self.spline.fit(np.clip(a[:,self.cols],-8,8))
        self.lr=LogisticRegression(C=self.c,solver="lbfgs",max_iter=1000,random_state=SEED)
        self.lr.fit(self._design(x),y,sample_weight=weights)
        return self

    def _design(self,x):
        a=self.scaler.transform(x)
        if self.cols:
            return np.column_stack((a,self.spline.transform(np.clip(a[:,self.cols],-8,8))))
        return a

    def predict_proba(self,x):
        return self.lr.predict_proba(self._design(x))


def _tune_split(tune):
    tune=np.asarray(tune,dtype=int)
    if len(tune)<40 or np.any(np.diff(tune)<=0):
        raise ValueError("tuning window too short or unsorted")
    mid=len(tune)//2
    return tune[:mid-2],tune[mid+2:]


def _raw(models,x,names):
    out={k:model.predict_proba(x)[:,1].astype(float) for k,model in models.items()}
    out["market_prior"]=_prior(x,names)
    return out


def _component_score(models,calibrators,x,names):
    return {k:calibrators[k].predict_proba(_logit(p).reshape(-1,1))[:,1]
            for k,p in _raw(models,x,names).items()}


def _fit(x,y,names,enc,tune,cal,gate,*,rounds,threads,device):
    from sklearn.linear_model import LogisticRegression
    from threadpoolctl import threadpool_limits
    from xgboost import XGBClassifier,build_info
    if device=="cuda" and not build_info().get("USE_CUDA",False):
        raise ValueError("CUDA-enabled XGBoost required")
    select,component_cal=_tune_split(tune)
    snap=x[:,-1,:]
    a,b,w=market_training_rows(x,y,enc,multi=False)
    aa,bb,ww=market_training_rows(x,y,enc,multi=True)
    cols=tuple(names.index(k) for k in SPLINE_NAMES if k in names)
    if not cols:
        raise ValueError("missing additive feature schema")
    models={}
    trials={}
    with threadpool_limits(limits=threads):
        linear={c:_Logistic(c).fit(a,b,w) for c in C_GRID}
        trials["linear"]={str(c):float(np.mean((m.predict_proba(snap[select])[:,1]-y[select])**2))
                          for c,m in linear.items()}
        selected_c=min(C_GRID,key=lambda c:(trials["linear"][str(c)],c))
        models["logistic_control"]=linear[.1]
        models["tuned_logistic"]=linear[selected_c]
        # Same C and total weight per market as snapshot variant.
        models["multi_checkpoint_logistic"]=_Logistic(selected_c).fit(aa,bb,ww)
        additive={c:_Logistic(c,cols).fit(a,b,w) for c in (.01,.1,1.)}
        trials["additive"]={str(c):float(np.mean((m.predict_proba(snap[select])[:,1]-y[select])**2))
                            for c,m in additive.items()}
        additive_c=min(additive,key=lambda c:(trials["additive"][str(c)],c))
        models["additive_logistic"]=additive[additive_c]
        models["binary_xgb"]=XGBClassifier(n_estimators=rounds,max_depth=4,learning_rate=.035,
            min_child_weight=20,reg_lambda=12.,subsample=.85,colsample_bytree=.85,
            tree_method="hist",n_jobs=threads,random_state=SEED,eval_metric="logloss",device=device).fit(a,b)
        actual=json.loads(models["binary_xgb"].get_booster().save_config())["learner"]["generic_param"]["device"]
        if device=="cuda" and not actual.startswith("cuda"):
            raise ValueError("XGBoost silently fell back to CPU")
        raw=_raw(models,snap[component_cal],names)
        calibrators={k:LogisticRegression(max_iter=500).fit(_logit(p).reshape(-1,1),y[component_cal])
                     for k,p in raw.items()}
        pc=_component_score(models,calibrators,snap[cal],names)
        matrix=np.column_stack([pc[k] for k in COMPONENTS])
        z=snap[cal,names.index("btc_normalized_distance")]
        global_w=fit_weights(y[cal],matrix)
        local_w=regime_weights(y[cal],matrix,z,global_w)
        diagnostics=dict(selected_c=selected_c,additive_c=additive_c,tuning_brier=trials,
            selection_markets=len(select),component_calibration_markets=len(component_cal),
            blend_fit_markets=len(cal),multi_checkpoint_rows=len(aa),multi_checkpoint_total_weight=float(ww.sum()),
            global_weights=dict(zip(COMPONENTS,map(float,global_w))),
            near_weights=dict(zip(COMPONENTS,map(float,local_w[0]))),
            far_weights=dict(zip(COMPONENTS,map(float,local_w[1]))),
            near_blend_fit=int(np.sum(np.abs(z)<=NEAR)),far_blend_fit=int(np.sum(np.abs(z)>NEAR)),
            xgb_device=actual)
        stage=(models,calibrators,global_w,local_w,diagnostics,{})
        pg=_score(stage,snap[gate],names)
        thresholds={k:choose_gate(y[gate],p)["threshold"] for k,p in pg.items()}
    return (*stage[:-1],thresholds)


def _score(stage,x,names):
    models,calibrators,global_w,local_w,_,_=stage
    p=_component_score(models,calibrators,x,names)
    matrix=np.column_stack([p[k] for k in COMPONENTS])
    p["global_blend"]=np.clip(matrix@global_w,0,1)
    p["regime_blend"]=blend(matrix,x[:,names.index("btc_normalized_distance")],local_w)
    return p


def benchmark(x,y,names,*,rounds=160,threads=4,device="cpu"):
    from threadpoolctl import threadpool_limits
    x,y=np.asarray(x,dtype=float),np.asarray(y)
    names=list(names)
    if (x.ndim!=3 or x.shape[1]!=len(CHECKPOINTS) or x.shape[2]!=len(names)
        or len(set(names))!=len(names) or y.shape!=(len(x),) or not np.isin(y,[0,1]).all()
        or not np.isfinite(x).all() or min(rounds,threads)<1 or device not in ("cpu","cuda")):
        raise ValueError("invalid sequence benchmark inputs")
    pooled={}
    labels=[]
    folds=[]
    for enc,tune,cal,val in research_folds(len(y)):
        c,g=split_calibration(cal)
        print(f"V14: fold {len(folds)+1}/3",file=sys.stderr,flush=True)
        stage=_fit(x,y,names,enc,tune,c,g,rounds=rounds,threads=threads,device=device)
        with threadpool_limits(limits=threads):
            values=_score(stage,x[val,-1,:],names)
        for k,p in values.items():
            pooled.setdefault(k,[]).extend(p)
        labels.extend(y[val])
        folds.append(dict(fit=len(enc),validation=len(val),gate=len(g),**stage[4],thresholds=stage[5],
            metrics={k:_metrics(y[val],p) for k,p in values.items()},
            gate_metrics={k:gate_metrics(y[val],p,stage[5][k]) for k,p in values.items()}))
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,
                evaluated_markets=len(labels),folds=folds,
                **_summaries(np.asarray(labels),{k:np.asarray(v) for k,v in pooled.items()},"logistic_control"))


def _external(stage,x,y,names,p,q,threads):
    from threadpoolctl import threadpool_limits
    with threadpool_limits(limits=threads):
        values=_score(stage,x,names)
    values.update(v5=p,incumbent=q)
    z=x[:,names.index("btc_normalized_distance")]
    regimes={}
    for name,mask in (("near_strike",np.abs(z)<=NEAR),("outside_near_strike",np.abs(z)>NEAR)):
        regimes[name]=dict(n=int(mask.sum()),metrics={k:_metrics(y[mask],p[mask]) for k,p in values.items()}) if mask.any() else dict(n=0)
    return dict(**_summaries(y,values,"incumbent"),scored_markets=len(y),regime_metrics=regimes,
                frozen_gate={k:gate_metrics(y,values[k],t) for k,t in stage[5].items()})


def run(root,*,rounds=160,threads=4,device="cpu"):
    from .live import load_default_bundle
    from .evaluate import _predict_bundle_candidate,_holdout_executor,_verified_pipeline
    from .final_history import _forecasts
    from .forward_feature_evidence_480 import load_forward_snapshot
    from .features import derive_causal_interactions
    if min(rounds,threads)<1 or device not in ("cpu","cuda"):
        raise ValueError("invalid training settings")
    root=Path(root).resolve()
    frozen=load_frozen(root/FILENAME)
    bundle=load_default_bundle(root)
    incumbent=_verified_pipeline(bundle)
    architecture=dict(outcome_model_name=incumbent.outcome_model_name,
                      outcome_feature_count=len(incumbent.outcome_feature_names),
                      weights=incumbent.stacker.weights)
    x,rows,n,names=load_sequences(root,frozen)
    names=list(names)
    x=x.astype(float)
    # Restore original final feature precision rather than V11's float32 copy.
    x[:,-1,:]=np.asarray([[r.features[k] for k in names] for r in rows])
    y=np.asarray([r.label_yes for r in rows])
    development=benchmark(x[:n],y[:n],names,rounds=rounds,threads=threads,device=device)
    w=n//10
    enc=np.arange(n-3*w-4)
    tune=np.arange(n-3*w,n-2*w-4)
    c,g=split_calibration(np.arange(n-2*w,n))
    print("V14: final refit and incumbent replay",file=sys.stderr,flush=True)
    stage=_fit(x[:n],y[:n],names,enc,tune,c,g,rounds=rounds,threads=threads,device=device)
    tail=rows[n:]
    with _holdout_executor() as executor:
        q=np.asarray(_predict_bundle_candidate(bundle,tail,structural_executor=executor,gpu_backends={}))
    p=np.asarray(replay_frozen(frozen,tail),dtype=float)
    xx=x[n:,-1,:]
    yy=y[n:]
    historical=_external(stage,xx,yy,names,p,q,threads)
    historical["live_fusion_replayed"]=False
    mask=np.asarray([r.checkpoint_ts_ns>bundle.boundaries.calibration_end_ts_ns for r in tail])
    if mask.any():
        historical["after_incumbent_calibration"]=_external(stage,xx[mask],yy[mask],names,p[mask],q[mask],threads)
    pairs,meta=load_saved_pairs(root)
    finals={f.scheduled_ts_ns:f for f in _forecasts(root) if f.checkpoint_seconds==480}
    valid=[]
    skipped=0
    for label,v5,inc,ts,bid,ask,issued,fusion in pairs:
        try:
            snap=load_forward_snapshot(root,finals[ts])
            if snap.status!="FEATURES_OK":
                raise ValueError("invalid snapshot")
            values={**snap.features,**derive_causal_interactions(snap.features)}
            vector=[values[k] for k in names]
            if not np.isfinite(vector).all():
                raise ValueError("nonfinite snapshot")
            valid.append((label,v5,inc,vector))
        except (OSError,ValueError,KeyError,TypeError):
            skipped+=1
    saved=dict(meta,feature_replay_excluded=skipped,scored_markets=len(valid),prospective=False)
    if valid:
        labels,pp,qq,vectors=zip(*valid)
        saved.update(_external(stage,np.asarray(vectors),np.asarray(labels),names,np.asarray(pp),np.asarray(qq),threads))
    return dict(status="HISTORICAL_RESEARCH_ONLY",promotion_allowed=False,production_changed=False,
        protected_lockbox_used=False,development_markets=n,checkpoints=list(CHECKPOINTS),
        inference_checkpoint=480,device=device,incumbent_architecture=architecture,development=development,final_fit=stage[4],
        final_thresholds=stage[5],reserved_history=historical,saved_live_history=saved,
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
