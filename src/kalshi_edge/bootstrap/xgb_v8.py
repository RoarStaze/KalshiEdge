"""V8 causal feature research: historical-only, no trading or promotion."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import sys

import numpy as np

from .platonic import _logit,_metrics,research_folds,load_development
from .platonic_v2 import _paired_inputs,matched_coverage,paired_block_delta
from .xgb_v4 import split_calibration,choose_gate,gate_metrics,_configurations
from .xgb_v5 import FILENAME,load_frozen
from .xgb_v5_historical import historical_rows,development_count,replay_frozen
from .xgb_v6 import load_saved_pairs

REQUIRED=("btc_close","strike","seconds_remaining","kalshi_mid","kalshi_quote_available",
          "btc_return_15s","btc_return_60s","btc_return_300s",
          "btc_return_15s_available","btc_return_60s_available","btc_return_300s_available",
          "btc_realized_vol_15s","btc_realized_vol_60s","btc_realized_vol_300s",
          "btc_base_volume_15s","btc_base_volume_60s","btc_base_volume_300s",
          "btc_taker_buy_imbalance_15s","btc_taker_buy_imbalance_60s","btc_taker_buy_imbalance_300s",
          "kalshi_yes_taker_imbalance_60s","kalshi_trade_volume_60s",
          "btc_market_high_excursion_bps","btc_market_low_excursion_bps")
SEED=73115


def augment(x,names):
    """Row-local transforms; never consult other markets, timestamps or outcomes."""
    from scipy.special import ndtr
    x=np.asarray(x,dtype=float)
    names=tuple(names)
    if (x.ndim!=2 or x.shape[1]!=len(names) or len(set(names))!=len(names)
        or not set(REQUIRED).issubset(names) or not np.isfinite(x).all()):
        raise ValueError("missing, duplicate or invalid causal features")
    def col(k):
        return x[:,names.index(k)]
    def ratio(a,b,limit=20.):
        return np.clip(np.divide(a,b,out=np.zeros_like(a),where=b>1e-12),-limit,limit)
    close,strike,remaining=(col(k) for k in ("btc_close","strike","seconds_remaining"))
    if np.any((close<=0)|(strike<=0)|(remaining<=0)):
        raise ValueError("invalid causal price or horizon")
    vol={h:np.maximum(col(f"btc_realized_vol_{h}s"),0.) for h in (15,60,300)}
    valid={h:(col(f"btc_return_{h}s_available")==1)&(col(f"btc_return_{h}s")>-1)
           for h in (15,60,300)}
    ret={h:np.where(valid[h],np.log1p(np.maximum(col(f"btc_return_{h}s"),-.999999)),0.)
         for h in (15,60,300)}
    drift={h:ret[h]/h for h in ret}
    sigma=vol[60]
    dist=np.log(close/strike)
    horizon=np.sqrt(remaining)
    scale=sigma*horizon
    have_scale=scale>1e-12
    z=ratio(dist,scale)
    p=np.where(have_scale,ndtr(z),.5)
    momentum=[
        ratio(ret[15],vol[15]*np.sqrt(15.)),
        ratio(ret[60],sigma*np.sqrt(60.)),
        ratio(ret[300],vol[300]*np.sqrt(300.)),
        np.where(valid[15]&valid[60],ratio((drift[15]-drift[60])*np.sqrt(60.),sigma),0.),
        np.where(valid[60]&valid[300],ratio((drift[60]-drift[300])*np.sqrt(300.),vol[300]),0.),
        ratio(vol[15],sigma),ratio(sigma,vol[300]),
        np.where(valid[15]&valid[60],np.sign(ret[15])*np.sign(ret[60]),0.),
        np.where(valid[60]&valid[300],np.sign(ret[60])*np.sign(ret[300]),0.),
    ]
    # Diffusion endpoint approximation, NOT an exact settlement or barrier-hitting probability.
    strike_features=[have_scale.astype(float),z,p,
        ratio(dist,vol[300]*horizon),
        np.where(have_scale&valid[60],ndtr(ratio(dist+drift[60]*remaining,scale)),.5),
        np.where(have_scale&valid[300],ndtr(ratio(dist+drift[300]*remaining,scale)),.5),
        ratio(np.abs(dist),sigma*np.sqrt(60.)),
        ratio(dist*10000.-col("btc_market_low_excursion_bps"),
              col("btc_market_high_excursion_bps")-col("btc_market_low_excursion_bps"),1.),
        np.where((col("kalshi_quote_available")==1)&have_scale,
                 p-np.clip(col("kalshi_mid"),0.,1.),0.),
    ]
    flow={h:np.clip(col(f"btc_taker_buy_imbalance_{h}s"),-1.,1.) for h in (15,60,300)}
    volume={h:np.maximum(col(f"btc_base_volume_{h}s"),0.) for h in (15,60,300)}
    flow_features=[
        np.where((volume[15]>0)&(volume[60]>0),flow[15]-flow[60],0.),
        np.where((volume[60]>0)&(volume[300]>0),flow[60]-flow[300],0.),
        ratio(volume[15]*4.,volume[60],8.),
        ratio(volume[60]*5.,volume[300],8.),
        np.where(valid[15]&(volume[15]>0),flow[15]*np.sign(ret[15]),0.),
        np.where(valid[60]&(volume[60]>0),flow[60]*np.sign(ret[60]),0.),
        np.where(have_scale&(volume[60]>0),flow[60]/(1.+np.abs(z)),0.),
        np.where(have_scale&(volume[60]>0),-np.sign(z)*flow[60]/(1.+np.abs(z)),0.),
        np.where((volume[60]>0)&(col("kalshi_trade_volume_60s")>0),
                 flow[60]-np.clip(col("kalshi_yes_taker_imbalance_60s"),-1.,1.),0.),
        np.where(valid[15]&(volume[15]>0),
                 flow[15]*ratio(ret[15],sigma*np.sqrt(15.)),0.),
    ]
    parts=[x]
    groups={}
    offset=x.shape[1]
    for name,values in (("momentum",momentum),("strike",strike_features),("flow",flow_features)):
        arr=np.column_stack(values)
        groups[name]=tuple(range(offset,offset+arr.shape[1]))
        offset+=arr.shape[1]
        parts.append(arr)
    expanded=np.column_stack(parts)
    if not np.isfinite(expanded).all():
        raise ValueError("nonfinite engineered feature")
    return expanded,groups


@dataclass(frozen=True)
class Candidate:
    columns:tuple[int,...]
    model:object


def fit_candidates(x,y,names,*,config,threads=4):
    from xgboost import XGBClassifier
    x=np.asarray(x,dtype=float)
    y=np.asarray(y)
    a,groups=augment(x,names)
    if y.shape!=(len(x),) or set(np.unique(y))!={0,1} or threads<1:
        raise ValueError("both binary training classes and positive threads required")
    full=tuple(range(a.shape[1]))
    variants={"raw_xgb":tuple(range(x.shape[1])),"full_xgb":full}
    variants.update({"drop_"+k:tuple(i for i in full if i not in cols) for k,cols in groups.items()})
    result={}
    for key,cols in variants.items():
        model=XGBClassifier(**config,tree_method="hist",n_jobs=threads,
                            random_state=SEED,eval_metric="logloss")
        model.fit(a[:,cols],y)
        result[key]=Candidate(cols,model)
    return result


def score_candidates(models,x,names):
    a,_=augment(x,names)
    return {k:v.model.predict_proba(a[:,v.columns])[:,1].astype(float)
            for k,v in models.items()}


def _fit_stage(x,y,names,enc,tune,cal,gate,*,config,threads):
    from sklearn.linear_model import LogisticRegression
    models=fit_candidates(x[enc],y[enc],names,config=config,threads=threads)
    t=score_candidates(models,x[tune],names)
    trials={k:float(np.mean((p-y[tune])**2)) for k,p in t.items()}
    selected=min(trials,key=lambda k:(trials[k],k!="raw_xgb",k))
    calibration=score_candidates(models,x[cal],names)
    g=score_candidates(models,x[gate],names)
    if len(np.unique(y[cal]))!=2:
        raise ValueError("calibration needs both classes")
    calibrators={}
    thresholds={}
    for k,p in calibration.items():
        lr=LogisticRegression(max_iter=500).fit(_logit(p).reshape(-1,1),y[cal])
        calibrators[k]=lr
        thresholds[k]=choose_gate(y[gate],lr.predict_proba(_logit(g[k]).reshape(-1,1))[:,1])["threshold"]
    thresholds["tuned_features"]=thresholds[selected]
    return models,calibrators,thresholds,selected,trials


def _score_stage(stage,x,names):
    models,calibrators,_,selected,_=stage
    raw=score_candidates(models,x,names)
    p={k:calibrators[k].predict_proba(_logit(v).reshape(-1,1))[:,1] for k,v in raw.items()}
    p["tuned_features"]=p[selected]
    return p


def _summaries(y,values,ref):
    return dict(pooled={k:_metrics(y,v) for k,v in values.items()},
                common_69_gate={k:gate_metrics(y,v,.69) for k,v in values.items()},
                common_90_gate={k:gate_metrics(y,v,.9) for k,v in values.items()},
                matched_coverage={k:{f"{c:.2f}":matched_coverage(y,v,c) for c in (.25,.4,.6)}
                                  for k,v in values.items()},
                paired_vs_reference={k:paired_block_delta(y,v,values[ref]) for k,v in values.items()},
                reference=ref)


def benchmark(x,y,names,*,config,threads=4):
    x,y=np.asarray(x,dtype=float),np.asarray(y)
    if y.shape!=(len(x),) or not np.isin(y,[0,1]).all():
        raise ValueError("invalid outcomes")
    pooled={}
    masks={}
    labels=[]
    reports=[]
    for enc,tune,cal,val in research_folds(len(y)):
        calibration,gate=split_calibration(cal)
        stage=_fit_stage(x,y,names,enc,tune,calibration,gate,config=config,threads=threads)
        values=_score_stage(stage,x[val],names)
        thresholds=stage[2]
        for k,p in values.items():
            pooled.setdefault(k,[]).extend(p)
            mask=np.zeros(len(p),dtype=bool) if thresholds[k] is None else np.maximum(p,1-p)>=thresholds[k]
            masks.setdefault(k,[]).extend(mask)
        labels.extend(y[val])
        reports.append(dict(fit=len(enc),tuning=len(tune),calibration=len(calibration),gate=len(gate),
                            validation=len(val),selected=stage[3],tuning_brier=stage[4],
                            thresholds=thresholds,metrics={k:_metrics(y[val],p) for k,p in values.items()}))
    y=np.asarray(labels)
    values={k:np.asarray(v) for k,v in pooled.items()}
    frozen={}
    for k,p in values.items():
        m=np.asarray(masks[k],dtype=bool)
        count=int(m.sum())
        right=int(np.sum(m&((p>=.5)==y)))
        frozen[k]=dict(qualified=count,correct=right,coverage=count/len(y),accuracy=right/count if count else None)
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,
                evaluated_markets=len(y),folds=reports,frozen_gate=frozen,
                **_summaries(y,values,"raw_xgb"))


def _matrix(rows,names):
    return np.asarray([[r.features[k] for k in names] for r in rows],dtype=float)


def _fixed_final_stage(x,y,names,config,threads):
    # Match the original V5 fitting/tuning/calibration/gate split exactly.
    n=len(y)
    w=n//10
    enc=np.arange(n-3*w-4)
    tune=np.arange(n-3*w,n-2*w-4)
    cal,gate=split_calibration(np.arange(n-2*w,n))
    return _fit_stage(x,y,names,enc,tune,cal,gate,config=config,threads=threads)


def _external_summary(stage,x,y,names,p,q):
    values=_score_stage(stage,x,names)
    values.update(v5=np.asarray(p),incumbent=np.asarray(q))
    return dict(**_summaries(y,values,"incumbent"),
                paired_vs_v5={k:paired_block_delta(y,v,values["v5"]) for k,v in values.items()},
                frozen_gate={k:gate_metrics(y,values[k],t) for k,t in stage[2].items()})


def run(root,threads=4):
    from .live import load_default_bundle
    from .training import _verified_dataset_metadata
    from .evaluate import _predict_bundle_candidate,_holdout_executor
    from .final_history import _forecasts
    from .forward_feature_evidence_480 import load_forward_snapshot
    root=Path(root).resolve()
    frozen=load_frozen(root/FILENAME)
    bundle=load_default_bundle(root)
    x,y,_,digest=load_development(root)
    _,_,_,names,hashes=_verified_dataset_metadata(root)
    m=frozen.metadata
    if digest!=m["dataset_sha256"] or hashes["derived/features.parquet"]!=digest or list(names)!=m["feature_names"] or len(y)!=development_count(m):
        raise ValueError("historical development no longer matches frozen V5")
    # Fixed architecture chosen before this run. All feature ablations share it.
    config=m["parameters"]
    print("V8: chronological development feature ablations",file=sys.stderr,flush=True)
    development=benchmark(x,y,names,config=config,threads=threads)
    print("V8: fit final historical candidates",file=sys.stderr,flush=True)
    stage=_fixed_final_stage(x,y,names,config,threads)
    result=dict(status="HISTORICAL_RESEARCH_ONLY",promotion_allowed=False,production_changed=False,
                protected_lockbox_used=False,dataset_sha256=digest,development_markets=len(y),
                incumbent_sha256=bundle.bundle_sha256,v5_sha256=m["sha256"],
                config=config,development=development,final_selected=stage[3],
                final_tuning_brier=stage[4],final_thresholds=stage[2])
    rows,_,cutoff=historical_rows(root,frozen)
    if rows:
        print(f"V8: replay actual incumbent base model on {len(rows)} reserved markets",file=sys.stderr,flush=True)
        with _holdout_executor() as executor:
            q=np.asarray(_predict_bundle_candidate(bundle,rows,structural_executor=executor,gpu_backends={}))
        yy=np.asarray([r.label_yes for r in rows])
        xx=_matrix(rows,names)
        pp=replay_frozen(frozen,rows)
        result["reserved_history"]=_external_summary(stage,xx,yy,names,pp,q)
        ts=np.asarray([r.checkpoint_ts_ns for r in rows],dtype=np.int64)
        mask=ts>bundle.boundaries.calibration_end_ts_ns
        result["reserved_history"].update(scored_markets=len(rows),incumbent_after_calibration=int(mask.sum()),
                                           incumbent_after_lockbox=int((ts>bundle.boundaries.lockbox_end_ts_ns).sum()),
                                           live_fusion_replayed=False,consumed_end_ns=cutoff)
        if mask.any():
            result["reserved_after_incumbent_calibration"]=_external_summary(stage,xx[mask],yy[mask],names,pp[mask],q[mask])
    else:
        result["reserved_history"]={"status":"NO_RESERVED_ROWS"}
    pairs,meta=load_saved_pairs(root)
    finals={f.scheduled_ts_ns:f for f in _forecasts(root) if f.checkpoint_seconds==480}
    valid=[]
    skipped=0
    from .features import derive_causal_interactions
    for yy,pp,qq,ts,bid,ask,issued,fusion in pairs:
        try:
            snap=load_forward_snapshot(root,finals[ts])
            values={**snap.features,**derive_causal_interactions(snap.features)}
            vector=[values[k] for k in names]
            if not np.isfinite(vector).all():
                raise ValueError("nonfinite snapshot")
            valid.append((yy,pp,qq,vector))
        except (OSError,ValueError,KeyError,TypeError):
            skipped+=1
    info=dict(meta,feature_replay_excluded=skipped,scored_markets=len(valid),prospective=False)
    if valid:
        yy,pp,qq,xx=zip(*valid)
        info.update(_external_summary(stage,np.asarray(xx),np.asarray(yy),names,np.asarray(pp),np.asarray(qq)))
    result["saved_live_history"]=info
    return result


def main():
    from .config import BootstrapSettings
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--threads",type=int,default=4)
    args=parser.parse_args()
    print(json.dumps(run(args.root,args.threads),indent=2,allow_nan=False))


if __name__=="__main__":
    main()
