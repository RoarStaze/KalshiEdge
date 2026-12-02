"""V16: predict forecast correctness, not a new direction; research only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import numpy as np

from .platonic import _logit,research_folds
from .xgb_v4 import _wilson
from .xgb_v5 import FILENAME,load_frozen
from .xgb_v5_historical import replay_frozen
from .xgb_v6 import load_saved_pairs
from .xgb_v8 import _summaries
from .xgb_v11 import CHECKPOINTS,load_sequences
from .xgb_v15 import _fit as fit_base,_score as score_base,StableScaler

PRIMARY="global_blend"
MEMBERS=("full_multi","incumbent_recent","selected_xgb","full_xgb","market_prior")
COVERAGES=(.10,.25,.40,.60)
THRESHOLDS=(.69,.72,.75,.78,.80,.82,.84,.86,.88,.90,.92,.94,.95)
METHODS=("primary_confidence","agreement_penalty","coinflip_penalty",
         "meta_confidence","meta_disagreement","meta_nonlinear")
SEED=73115


def split_meta(indices):
    """Three ordered disjoint blocks: blend fit, meta fit, gate fit."""
    indices=np.asarray(indices,dtype=int)
    if indices.ndim!=1 or len(indices)<36 or np.any(np.diff(indices)<=0):
        raise ValueError("invalid meta partition")
    a,b=len(indices)//3,2*len(indices)//3
    return indices[:a-4],indices[a:b-4],indices[b:]


def _paired(y,p,score=None):
    y,p=np.asarray(y),np.asarray(p,dtype=float)
    if (y.ndim!=1 or p.shape!=y.shape or not len(y) or not np.isin(y,[0,1]).all()
        or not np.isfinite(p).all() or np.any((p<0)|(p>1))):
        raise ValueError("invalid outcomes or primary probabilities")
    if score is not None:
        score=np.asarray(score,dtype=float)
        if score.shape!=y.shape or not np.isfinite(score).all() or np.any((score<0)|(score>1)):
            raise ValueError("invalid correctness scores")
    return y,p,score


def correctness(y,p):
    y,p,_=_paired(y,p)
    return ((p>=.5)==y).astype(int)


def _rank(score,coverage):
    if not 0<coverage<=1:
        raise ValueError("invalid coverage")
    count=max(1,int(np.floor(len(score)*coverage)))
    return np.argsort(-score,kind="stable")[:count]


def rank_metrics(y,p,score,coverage):
    """Descriptive matched top-k only; never deployed as a cutoff."""
    y,p,score=_paired(y,p,score)
    idx=_rank(score,coverage)
    right=int(correctness(y,p)[idx].sum())
    return dict(selected=len(idx),correct=right,coverage=len(idx)/len(y),accuracy=right/len(idx))


def fixed_metrics(y,p,score,threshold):
    """Keep original 69% probability floor; scores cannot reverse directions."""
    y,p,score=_paired(y,p,score)
    if threshold is not None and not .5<=threshold<=1:
        raise ValueError("invalid fixed threshold")
    mask=np.zeros(len(y),dtype=bool) if threshold is None else (
        (np.maximum(p,1-p)>=.69)&(score>=threshold))
    n=int(mask.sum())
    k=int(correctness(y,p)[mask].sum())
    return dict(threshold=threshold,qualified=n,correct=k,coverage=n/len(y),
                accuracy=k/n if n else None,wilson_lower=_wilson(k,n))


def choose_cutoff(y,p,score,*,target=.90,minimum=50):
    if not .5<target<1 or minimum<1:
        raise ValueError("invalid reliability screen")
    options=[]
    for t in THRESHOLDS:
        m=fixed_metrics(y,p,score,t)
        if m["qualified"]>=minimum and m["wilson_lower"]>=target:
            options.append(m)
    return max(options,key=lambda m:(m["qualified"],-m["threshold"]))["threshold"] if options else None


def uncertainty_features(x,names,probs):
    """All predictors and features are contemporaneous; no outcomes enter here."""
    x=np.asarray(x,dtype=float)
    names=list(names)
    if x.ndim!=2 or x.shape[1]!=len(names) or len(set(names))!=len(names) or not np.isfinite(x).all():
        raise ValueError("invalid uncertainty feature schema")
    p=np.asarray(probs[PRIMARY],dtype=float)
    m=np.column_stack([np.asarray(probs[k],dtype=float) for k in MEMBERS])
    if p.shape!=(len(x),) or m.shape!=(len(x),len(MEMBERS)) or not np.isfinite(m).all() or not np.isfinite(p).all() or np.any((m<0)|(m>1)) or np.any((p<0)|(p>1)):
        raise ValueError("invalid disagreement probabilities")
    direction=np.where(p>=.5,1.,-1.)
    confidence=np.maximum(p,1-p)
    disagree=np.mean((m>=.5)!=(p[:,None]>=.5),axis=1)
    aligned=.5+direction[:,None]*(m-.5)
    z=np.clip(x[:,names.index("btc_normalized_distance")],-20,20)
    vol=x[:,names.index("btc_realized_vol_60s")]
    if np.any(vol<0):
        raise ValueError("invalid volatility")
    quote=x[:,names.index("kalshi_quote_available")]>0
    trade=x[:,names.index("kalshi_trade_available")]>0
    # Direction-aligned probabilities distinguish supportive from conflicting
    # predictions, without letting the correctness head choose a new side.
    cols=[confidence,disagree,np.std(m,axis=1),np.ptp(m,axis=1),
          np.mean(aligned,axis=1),np.min(aligned,axis=1),
          np.abs(z),z*direction,np.log1p(vol*10000),quote.astype(float),trade.astype(float),
          (np.abs(z)<=.2).astype(float)]
    for key in ("kalshi_spread","kalshi_quote_staleness_seconds","kalshi_trade_staleness_seconds"):
        if key in names:
            v=np.maximum(0.,x[:,names.index(key)])
            if key=="kalshi_spread" or key=="kalshi_quote_staleness_seconds":
                v=np.where(quote,v,0.)
            else:
                v=np.where(trade,v,0.)
            cols.append(np.log1p(v))
    return np.column_stack((*cols,aligned))


class _Constant:
    def __init__(self,p):
        self.p=float(p)
    def predict(self,x):
        return np.full(len(x),self.p)


class _Linear:
    def fit(self,x,y):
        from sklearn.linear_model import LogisticRegression
        self.scale=StableScaler().fit(x,np.ones(len(x)))
        self.model=LogisticRegression(C=.1,solver="lbfgs",max_iter=1000,random_state=SEED)
        self.model.fit(self.scale.transform(x),y)
        return self
    def predict(self,x):
        return self.model.predict_proba(self.scale.transform(x))[:,1]


class _Nonlinear:
    def fit(self,x,y):
        from sklearn.ensemble import HistGradientBoostingClassifier
        self.model=HistGradientBoostingClassifier(max_iter=40,learning_rate=.05,
            max_leaf_nodes=7,min_samples_leaf=30,l2_regularization=5.,
            early_stopping=False,random_state=SEED).fit(x,y)
        return self
    def predict(self,x):
        return self.model.predict_proba(x)[:,1]


def _fit_heads(x,y,names,probs):
    a=uncertainty_features(x,names,probs)
    target=correctness(y,probs[PRIMARY])
    if len(np.unique(target))<2:
        # Laplace-smoothed empirical frequency, no fabricated labels.
        fallback=_Constant((target.sum()+1)/(len(target)+2))
        return fallback,fallback,fallback
    return _Linear().fit(a[:,:1],target),_Linear().fit(a,target),_Nonlinear().fit(a,target)


def _scores(heads,x,names,probs):
    a=uncertainty_features(x,names,probs)
    c=a[:,0]
    return dict(primary_confidence=c,
        agreement_penalty=np.clip(c-.20*a[:,1],0,1),
        coinflip_penalty=np.clip(c-.20*a[:,1]-.10*a[:,11],0,1),
        meta_confidence=heads[0].predict(a[:,:1]),
        meta_disagreement=heads[1].predict(a),
        meta_nonlinear=heads[2].predict(a))


def _fit(x,y,names,incumbent_names,enc,tune,cal,*,rounds,threads,device):
    from threadpoolctl import threadpool_limits
    blend,meta,gate=split_meta(cal)
    # The V15 stacker uses only blend labels. Its gate computation does not
    # feed back into its component probabilities or ensemble weights.
    base=fit_base(x,y,names,incumbent_names,enc,tune,blend,gate,
                  rounds=rounds,threads=threads,device=device)
    with threadpool_limits(limits=threads):
        p=score_base(base,x[meta,-1,:],names)
        heads=_fit_heads(x[meta,-1,:],y[meta],names,p)
        q=score_base(base,x[gate,-1,:],names)
        s=_scores(heads,x[gate,-1,:],names,q)
        thresholds={k:choose_cutoff(y[gate],q[PRIMARY],v) for k,v in s.items()}
    info=dict(base_fit=len(enc),blend_fit=len(blend),meta_fit=len(meta),gate_fit=len(gate),
        meta_correct=int(correctness(y[meta],p[PRIMARY]).sum()),
        base_training=base[4],thresholds=thresholds)
    return base,heads,thresholds,info


def _score(stage,x,names,threads):
    from threadpoolctl import threadpool_limits
    base,heads,_,_=stage
    with threadpool_limits(limits=threads):
        p=score_base(base,x,names)
        s=_scores(heads,x,names,p)
    return p,s


def _accuracy_delta(y,p,s,q,t,coverage):
    """Fixed top-k membership block bootstrap; descriptive, not a deployable gate."""
    i,j=_rank(s,coverage),_rank(t,coverage)
    a,b=np.zeros(len(y),dtype=int),np.zeros(len(y),dtype=int)
    a[i]=1
    b[j]=1
    right_a=correctness(y,p)*a
    right_b=correctness(y,q)*b
    delta=float(right_a.sum()/a.sum()-right_b.sum()/b.sum())
    chunks=np.array([[right_a[k:k+96].sum(),a[k:k+96].sum(),
                     right_b[k:k+96].sum(),b[k:k+96].sum()]
                    for k in range(0,len(y),96)],dtype=float)
    result=dict(accuracy_gain=delta,block_markets=96,blocks=len(chunks),resamples=600,
                ci_low=None,ci_high=None)
    if len(chunks)<2:
        return result
    rng=np.random.default_rng(SEED)
    draws=chunks[rng.integers(0,len(chunks),size=(600,len(chunks)))].sum(axis=1)
    good=(draws[:,1]>0)&(draws[:,3]>0)
    if good.sum()>=100:
        lo,hi=np.quantile(draws[good,0]/draws[good,1]-draws[good,2]/draws[good,3],[.025,.975])
        result.update(ci_low=float(lo),ci_high=float(hi))
    return result


def _summarize(y,probs,scores,*,thresholds=None,reference=PRIMARY):
    primary=np.asarray(probs[PRIMARY])
    actual=correctness(y,primary)
    ref=np.asarray(probs[reference])
    ref_conf=np.maximum(ref,1-ref)
    # Same base direction for every uncertainty score. Actual incumbent and V5
    # are separate forecast directions, only used as evaluation controls.
    policies={k:(primary,s) for k,s in scores.items()}
    for k in ("incumbent","v5"):
        if k in probs:
            q=np.asarray(probs[k])
            policies[k]=(q,np.maximum(q,1-q))
    ranked={k:{f"{c:.2f}":rank_metrics(y,p,s,c) for c in COVERAGES}
            for k,(p,s) in policies.items()}
    paired={k:{f"{c:.2f}":_accuracy_delta(y,p,s,ref,ref_conf,c) for c in COVERAGES}
            for k,(p,s) in policies.items()}
    diagnostics={}
    for k,s in scores.items():
        a=np.clip(s,1e-7,1-1e-7)
        diagnostics[k]=dict(correctness_brier=float(np.mean((s-actual)**2)),
            correctness_log_loss=float(-np.mean(actual*np.log(a)+(1-actual)*np.log(1-a))),
            mean_score=float(np.mean(s)),primary_accuracy=float(actual.mean()),
            score_is_probability=k.startswith("meta_") or k=="primary_confidence")
    out=dict(scored_markets=len(y),primary=PRIMARY,comparison_reference=reference,
             matched_coverage=ranked,paired_accuracy_gain=paired,
             correctness_diagnostics=diagnostics,
             directional_forecasts=_summaries(y,probs,reference),
             common_69_floor={k:fixed_metrics(y,p,s,.69) for k,(p,s) in policies.items()})
    if thresholds is not None:
        out["frozen_gate"]={k:fixed_metrics(y,primary,s,thresholds[k]) for k,s in scores.items()}
    return out


def benchmark(x,y,names,incumbent_names,*,rounds=160,threads=4,device="cpu"):
    x,y=np.asarray(x,dtype=float),np.asarray(y)
    names=list(names)
    incumbent_names=list(incumbent_names)
    if (x.ndim!=3 or x.shape[1]!=len(CHECKPOINTS) or x.shape[2]!=len(names)
        or len(set(names))!=len(names) or not incumbent_names
        or not set(incumbent_names).issubset(names) or y.shape!=(len(x),)
        or not np.isin(y,[0,1]).all() or not np.isfinite(x).all()
        or min(rounds,threads)<1 or device not in ("cpu","cuda")):
        raise ValueError("invalid V16 research inputs")
    pooled={}
    scores={}
    masks={}
    labels=[]
    folds=[]
    for enc,tune,cal,val in research_folds(len(y)):
        print(f"V16: fold {len(folds)+1}/3, base + independent correctness heads",file=sys.stderr,flush=True)
        stage=_fit(x,y,names,incumbent_names,enc,tune,cal,rounds=rounds,threads=threads,device=device)
        p,s=_score(stage,x[val,-1,:],names,threads)
        for k,v in p.items():
            pooled.setdefault(k,[]).extend(v)
        for k,v in s.items():
            scores.setdefault(k,[]).extend(v)
            t=stage[2][k]
            mask=np.zeros(len(val),dtype=bool) if t is None else ((np.maximum(p[PRIMARY],1-p[PRIMARY])>=.69)&(v>=t))
            masks.setdefault(k,[]).extend(mask)
        labels.extend(y[val])
        folds.append(dict(validation=len(val),**stage[3],
            gate_metrics={k:fixed_metrics(y[val],p[PRIMARY],v,stage[2][k]) for k,v in s.items()}))
    yy=np.asarray(labels)
    pp={k:np.asarray(v) for k,v in pooled.items()}
    ss={k:np.asarray(v) for k,v in scores.items()}
    summary=_summarize(yy,pp,ss)
    right=correctness(yy,pp[PRIMARY])
    summary["pooled_frozen_gate"]={}
    for k,mask in masks.items():
        m=np.asarray(mask,dtype=bool)
        n=int(m.sum())
        c=int(right[m].sum())
        summary["pooled_frozen_gate"][k]=dict(qualified=n,correct=c,coverage=n/len(yy),
            accuracy=c/n if n else None,wilson_lower=_wilson(c,n))
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,
        evaluated_markets=len(yy),folds=folds,**summary)


def _external(stage,x,y,names,v5,incumbent,threads):
    p,s=_score(stage,x,names,threads)
    p.update(v5=np.asarray(v5),incumbent=np.asarray(incumbent))
    return _summarize(y,p,s,thresholds=stage[2],reference="incumbent")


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
    print("V16: final refit and incumbent replay",file=sys.stderr,flush=True)
    stage=_fit(x[:n],y[:n],names,incumbent_names,enc,tune,np.arange(n-2*w,n),
               rounds=rounds,threads=threads,device=device)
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
        inference_checkpoint=480,primary=PRIMARY,direction_changed_by_meta=False,
        incumbent_schema_retrospective=True,development=development,final_fit=stage[3],
        reserved_history=history,saved_live_history=saved,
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
