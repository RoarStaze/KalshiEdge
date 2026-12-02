"""V15: compact incumbent feature schema, causal selection and history weighting."""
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
from .xgb_v14 import _prior,_tune_split,fit_weights,regime_weights,blend,NEAR

SEED=73115
C_GRID=(.01,.1,1.)
SIZES=(12,18,30)
HALF_LIVES=(2880,8640,None)
COMPONENTS=("full_snapshot","full_multi","incumbent_snapshot","incumbent_multi",
            "incumbent_recent","selected_multi","selected_xgb","full_xgb","market_prior")


class StableScaler:
    """Centered, two-pass weighted variance; exact constant columns are neutral."""
    def fit(self,x,weights):
        x=np.asarray(x,dtype=float)
        w=np.asarray(weights,dtype=float)
        if (x.ndim!=2 or not len(x) or w.shape!=(len(x),) or not np.isfinite(x).all()
            or not np.isfinite(w).all() or np.any(w<0) or w.sum()<=0):
            raise ValueError("invalid weighted scaler inputs")
        # Anchor the mean before summing, avoiding rounding error on constant
        # large-valued columns. Sum nonnegative squares, not E[x^2]-E[x]^2.
        self.anchor=x[0].copy()
        delta=x-self.anchor
        self.offset=np.average(delta,axis=0,weights=w)
        centered=delta-self.offset
        var=np.average(centered*centered,axis=0,weights=w)
        if not np.isfinite(var).all():
            raise ValueError("nonfinite weighted variance")
        self.scale=np.sqrt(np.maximum(var,0.))
        self.constant=np.ptp(x,axis=0)==0
        self.scale=np.where(self.constant|(self.scale==0),1.,self.scale)
        return self

    def transform(self,x):
        x=np.asarray(x,dtype=float)
        if x.ndim!=2 or x.shape[1]!=len(self.scale) or not np.isfinite(x).all():
            raise ValueError("invalid scaler transform")
        z=((x-self.anchor)-self.offset)/self.scale
        z[:,self.constant]=0.
        if not np.isfinite(z).all():
            raise ValueError("nonfinite standardized input")
        return z


def market_weights(idx,*,half_life):
    idx=np.asarray(idx,dtype=int)
    if idx.ndim!=1 or not len(idx) or np.any(np.diff(idx)<=0):
        raise ValueError("market weights require increasing unique indices")
    if half_life is None:
        return np.ones(len(idx))
    if not np.isfinite(half_life) or half_life<=0:
        raise ValueError("invalid market half-life")
    w=np.exp2(-(idx[-1]-idx)/float(half_life))
    return w*(len(idx)/w.sum())


def select_columns(x,y,limit,*,redundancy=.98):
    """Fit-only relevance ranking, greedy absolute-correlation pruning."""
    x,y=np.asarray(x,dtype=float),np.asarray(y,dtype=float)
    if (x.ndim!=2 or y.shape!=(len(x),) or not np.isin(y,[0,1]).all()
        or len(np.unique(y))!=2 or limit<1 or not 0<redundancy<=1):
        raise ValueError("invalid feature selection inputs")
    scaler=StableScaler().fit(x,np.ones(len(x)))
    z=scaler.transform(x)
    yc=(y-y.mean())/y.std()
    relevance=np.abs(z.T@yc/len(y))
    corr=z.T@z/len(y)
    order=sorted(range(x.shape[1]),key=lambda j:(-float(relevance[j]),j))
    chosen=[]
    for j in order:
        if scaler.constant[j] or any(abs(corr[j,k])>=redundancy for k in chosen):
            continue
        chosen.append(j)
        if len(chosen)>=limit:
            break
    if not chosen:
        raise ValueError("no nonconstant features")
    return tuple(chosen)


class _Model:
    def __init__(self,cols,c):
        self.cols=tuple(cols)
        self.c=c

    def fit(self,x,y,w):
        from sklearn.linear_model import LogisticRegression
        a=x[:,self.cols]
        self.scaler=StableScaler().fit(a,w)
        self.lr=LogisticRegression(C=self.c,solver="lbfgs",max_iter=1000,random_state=SEED)
        self.lr.fit(self.scaler.transform(a),y,sample_weight=w)
        return self

    def predict(self,x):
        return self.lr.predict_proba(self.scaler.transform(x[:,self.cols]))[:,1]


class _Tree:
    def __init__(self,cols,rounds,threads,device):
        from xgboost import XGBClassifier,build_info
        if device=="cuda" and not build_info().get("USE_CUDA",False):
            raise ValueError("CUDA-enabled XGBoost required")
        self.cols=tuple(cols)
        self.device=device
        self.model=XGBClassifier(n_estimators=rounds,max_depth=4,learning_rate=.035,
            min_child_weight=20,reg_lambda=12.,subsample=.85,colsample_bytree=.85,
            tree_method="hist",n_jobs=threads,random_state=SEED,eval_metric="logloss",device=device)

    def fit(self,x,y):
        self.model.fit(x[:,self.cols],y)
        self.actual=json.loads(self.model.get_booster().save_config())["learner"]["generic_param"]["device"]
        if self.device=="cuda" and not self.actual.startswith("cuda"):
            raise ValueError("XGBoost silently fell back to CPU")
        # Host-resident arrays are intentional here. Use CPU inference after
        # verified GPU training, avoiding mismatched-device DMatrix fallback.
        self.model.set_params(device="cpu")
        return self

    def predict(self,x):
        return self.model.predict_proba(x[:,self.cols])[:,1].astype(float)


def _choose(x,y,w,cols,validation,labels):
    trials={}
    best=None
    for c in C_GRID:
        model=_Model(cols,c).fit(x,y,w)
        loss=float(np.mean((model.predict(validation)-labels)**2))
        trials[str(c)]=loss
        if best is None or loss<best[0]:
            best=(loss,model)
    return best[1],trials,best[0]


def _raw(models,x,names):
    out={k:m.predict(x) for k,m in models.items()}
    out["market_prior"]=_prior(x,names)
    return out


def _components(models,calibrators,x,names):
    return {k:calibrators[k].predict_proba(_logit(p).reshape(-1,1))[:,1]
            for k,p in _raw(models,x,names).items()}


def _score(stage,x,names):
    models,calibrators,w,local,_,_=stage
    values=_components(models,calibrators,x,names)
    matrix=np.column_stack([values[k] for k in COMPONENTS])
    values["global_blend"]=np.clip(matrix@w,0,1)
    values["regime_blend"]=blend(matrix,x[:,names.index("btc_normalized_distance")],local)
    return values


def _fit(x,y,names,incumbent_names,enc,tune,cal,gate,*,rounds,threads,device):
    from sklearn.linear_model import LogisticRegression
    from threadpoolctl import threadpool_limits
    select,component_cal=_tune_split(tune)
    snap=x[:,-1,:]
    train=snap[enc]
    labels=y[enc]
    steps=x.shape[1]
    multi=x[enc].reshape(-1,x.shape[2])
    multi_y=np.repeat(labels,steps)
    uniform=np.full(len(multi),1./steps)
    full=tuple(range(x.shape[2]))
    incumbent=tuple(names.index(k) for k in incumbent_names)
    validation=snap[select]
    vy=y[select]
    models={}
    trials={}
    with threadpool_limits(limits=threads):
        for k,data,outcome,weight,cols in (
            ("full_snapshot",train,labels,np.ones(len(enc)),full),
            ("full_multi",multi,multi_y,uniform,full),
            ("incumbent_snapshot",train,labels,np.ones(len(enc)),incumbent),
            ("incumbent_multi",multi,multi_y,uniform,incumbent)):
            models[k],trials[k],_=_choose(data,outcome,weight,cols,validation,vy)
        # Select recency half-life using only the earlier tuning partition.
        recency_trials={}
        best=None
        for half in HALF_LIVES:
            w=market_weights(enc,half_life=half)
            m,t,loss=_choose(multi,multi_y,np.repeat(w/steps,steps),incumbent,validation,vy)
            recency_trials[str(half)]=t
            if best is None or loss<best[0]:
                best=(loss,m,half,w)
        _,models["incumbent_recent"],half,w=best
        # Rank once on fit-only final snapshots; test nested pruned subsets.
        ranking=select_columns(train,labels,max(SIZES))
        selected_trials={}
        best=None
        for size in sorted({min(s,len(ranking)) for s in SIZES}):
            cols=ranking[:size]
            model,t,loss=_choose(multi,multi_y,uniform,cols,validation,vy)
            selected_trials[str(size)]=t
            if best is None or loss<best[0]:
                best=(loss,model,cols)
        _,models["selected_multi"],cols=best
        models["selected_xgb"]=_Tree(cols,rounds,threads,device).fit(train,labels)
        models["full_xgb"]=_Tree(full,rounds,threads,device).fit(train,labels)
        raw=_raw(models,snap[component_cal],names)
        calibrators={k:LogisticRegression(max_iter=500).fit(_logit(p).reshape(-1,1),y[component_cal])
                     for k,p in raw.items()}
        p=_components(models,calibrators,snap[cal],names)
        matrix=np.column_stack([p[k] for k in COMPONENTS])
        global_w=fit_weights(y[cal],matrix)
        local=regime_weights(y[cal],matrix,snap[cal,names.index("btc_normalized_distance")],global_w)
        info=dict(multi_rows=len(multi),multi_weight=float(uniform.sum()),
            incumbent_features=list(incumbent_names),selected_features=[names[i] for i in cols],
            fit_only_ranked_features=[names[i] for i in ranking],
            selected_c={k:m.c for k,m in models.items() if isinstance(m,_Model)},
            tuning_brier=trials,recency_tuning_brier=recency_trials,selected_tuning_brier=selected_trials,
            half_life_markets=half,recency_effective_markets=float(w.sum()**2/(w@w)),
            selection_markets=len(select),component_calibration_markets=len(component_cal),
            blend_fit_markets=len(cal),global_weights=dict(zip(COMPONENTS,map(float,global_w))),
            near_weights=dict(zip(COMPONENTS,map(float,local[0]))),
            far_weights=dict(zip(COMPONENTS,map(float,local[1]))),
            xgb_training_device=models["full_xgb"].actual,xgb_inference_device="cpu",
            exact_incumbent_schema_retrospective=True)
        stage=(models,calibrators,global_w,local,info,{})
        pg=_score(stage,snap[gate],names)
        thresholds={k:choose_gate(y[gate],p)["threshold"] for k,p in pg.items()}
    return (*stage[:-1],thresholds)


def benchmark(x,y,names,incumbent_names,*,rounds=160,threads=4,device="cpu"):
    from threadpoolctl import threadpool_limits
    x,y=np.asarray(x,dtype=float),np.asarray(y)
    names=list(names)
    incumbent_names=list(incumbent_names)
    if (x.ndim!=3 or x.shape[1]!=len(CHECKPOINTS) or x.shape[2]!=len(names)
        or len(set(names))!=len(names) or not incumbent_names
        or len(set(incumbent_names))!=len(incumbent_names) or not set(incumbent_names).issubset(names)
        or y.shape!=(len(x),) or not np.isin(y,[0,1]).all() or not np.isfinite(x).all()
        or min(rounds,threads)<1 or device not in ("cpu","cuda")):
        raise ValueError("invalid V15 benchmark inputs or incumbent schema")
    pooled={}
    labels=[]
    folds=[]
    for enc,tune,cal,val in research_folds(len(y)):
        c,g=split_calibration(cal)
        print(f"V15: fold {len(folds)+1}/3",file=sys.stderr,flush=True)
        stage=_fit(x,y,names,incumbent_names,enc,tune,c,g,rounds=rounds,threads=threads,device=device)
        with threadpool_limits(limits=threads):
            values=_score(stage,x[val,-1,:],names)
        for k,p in values.items():
            pooled.setdefault(k,[]).extend(p)
        labels.extend(y[val])
        folds.append(dict(fit=len(enc),validation=len(val),gate=len(g),**stage[4],
            thresholds=stage[5],metrics={k:_metrics(y[val],p) for k,p in values.items()},
            gate_metrics={k:gate_metrics(y[val],p,stage[5][k]) for k,p in values.items()}))
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,
                evaluated_markets=len(labels),folds=folds,
                **_summaries(np.asarray(labels),{k:np.asarray(v) for k,v in pooled.items()},"full_snapshot"))


def _external(stage,x,y,names,p,q,threads):
    from threadpoolctl import threadpool_limits
    with threadpool_limits(limits=threads):
        values=_score(stage,x,names)
    values.update(v5=np.asarray(p),incumbent=np.asarray(q))
    z=x[:,names.index("btc_normalized_distance")]
    regimes={}
    for k,mask in (("near_strike",np.abs(z)<=NEAR),("outside_near_strike",np.abs(z)>NEAR)):
        regimes[k]=dict(n=int(mask.sum()),metrics={name:_metrics(y[mask],v[mask]) for name,v in values.items()}) if mask.any() else dict(n=0)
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
    if device=="cuda":
        from xgboost import build_info
        if not build_info().get("USE_CUDA",False):
            raise ValueError("CUDA-enabled XGBoost required")
    root=Path(root).resolve()
    frozen=load_frozen(root/FILENAME)
    bundle=load_default_bundle(root)
    incumbent=_verified_pipeline(bundle)
    incumbent_names=list(incumbent.outcome_feature_names)
    x,rows,n,names=load_sequences(root,frozen)
    names=list(names)
    if incumbent.outcome_model_name!="logistic" or not set(incumbent_names).issubset(names):
        raise ValueError("expected compatible incumbent logistic schema")
    x=x.astype(float)
    x[:,-1,:]=np.asarray([[r.features[k] for k in names] for r in rows])
    y=np.asarray([r.label_yes for r in rows])
    development=benchmark(x[:n],y[:n],names,incumbent_names,rounds=rounds,threads=threads,device=device)
    w=n//10
    enc=np.arange(n-3*w-4)
    tune=np.arange(n-3*w,n-2*w-4)
    c,g=split_calibration(np.arange(n-2*w,n))
    print("V15: final compact-model refit and actual incumbent replay",file=sys.stderr,flush=True)
    stage=_fit(x[:n],y[:n],names,incumbent_names,enc,tune,c,g,rounds=rounds,threads=threads,device=device)
    tail=rows[n:]
    with _holdout_executor() as executor:
        q=np.asarray(_predict_bundle_candidate(bundle,tail,structural_executor=executor,gpu_backends={}))
    p=np.asarray(replay_frozen(frozen,tail))
    xx=x[n:,-1,:]
    yy=y[n:]
    history=_external(stage,xx,yy,names,p,q,threads)
    history["live_fusion_replayed"]=False
    mask=np.asarray([r.checkpoint_ts_ns>bundle.boundaries.calibration_end_ts_ns for r in tail])
    if mask.any():
        history["after_incumbent_calibration"]=_external(stage,xx[mask],yy[mask],names,p[mask],q[mask],threads)
    pairs,meta=load_saved_pairs(root)
    finals={f.scheduled_ts_ns:f for f in _forecasts(root) if f.checkpoint_seconds==480}
    valid=[]
    skipped=0
    for label,v5,inc,ts,bid,ask,issued,fusion in pairs:
        try:
            snap=load_forward_snapshot(root,finals[ts])
            if snap.status!="FEATURES_OK":
                raise ValueError("invalid snapshot")
            features={**snap.features,**derive_causal_interactions(snap.features)}
            vector=[features[k] for k in names]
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
        protected_lockbox_used=False,device=device,development_markets=n,checkpoints=list(CHECKPOINTS),
        inference_checkpoint=480,incumbent_feature_count=len(incumbent_names),incumbent_features=incumbent_names,
        incumbent_schema_retrospective=True,development=development,final_fit=stage[4],
        final_thresholds=stage[5],reserved_history=history,saved_live_history=saved,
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
