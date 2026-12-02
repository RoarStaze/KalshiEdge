"""V7: market-relative residual correction research, never a live decision path."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .platonic import _logit,_metrics
from .platonic_v2 import _paired_inputs,matched_coverage,paired_block_delta
from .platonic_v3 import OffsetCorrection
from .xgb_v4 import gate_metrics
from .xgb_v5 import _quote_proxy
from .xgb_v6 import folds,select_threshold,_decision_metrics,load_saved_pairs


def feature_matrix(p,q,bid,ask,volatility,distance,flow):
    p,q,bid,ask,volatility,distance,flow=(
        np.asarray(a,dtype=float) for a in (p,q,bid,ask,volatility,distance,flow))
    if p.ndim!=1 or any(a.shape!=p.shape for a in (q,bid,ask,volatility,distance,flow)):
        raise ValueError("unaligned causal feature vectors")
    if (not all(np.isfinite(a).all() for a in (p,q,volatility,distance,flow))
            or np.any((p<0)|(p>1)|(q<0)|(q>1)|(volatility<0))):
        raise ValueError("invalid causal feature values")
    valid=np.isfinite(bid)&np.isfinite(ask)&(bid>=0)&(ask<=1)&(bid<=ask)
    midpoint=np.where(valid,(bid+ask)/2,q)
    spread=np.where(valid,ask-bid,0.)
    gap=np.where(valid,_logit(midpoint)-_logit(q),0.)
    qlog=_logit(q)
    diff=_logit(p)-qlog
    vol=np.log1p(volatility*10000.)
    dist=np.clip(distance,-100.,100.)
    flow=np.clip(flow,-1.,1.)
    names=("above_logit","below_logit","above_indicator","v5_logit_gap",
           "quote_available","market_logit_gap","quote_spread",
           "volatility","distance_bps","taker_flow","volatility_direction",
           "volatility_v5_gap","volatility_market_gap")
    return np.column_stack((np.maximum(qlog,0),np.minimum(qlog,0),q>=.5,
                            diff,valid,gap,spread,vol,dist,flow,
                            vol*np.sign(qlog),vol*diff,vol*gap)),names


def run_experiment(y,p,q,timestamps,*,bid,ask,volatility,distance,flow,issued):
    y,p,q=_paired_inputs(y,p,q)
    n=len(y)
    t=np.asarray(timestamps)
    issued=np.asarray(issued,dtype=bool)
    bid,ask=np.asarray(bid,dtype=float),np.asarray(ask,dtype=float)
    if (t.shape!=(n,) or not np.isfinite(t).all() or np.any(np.diff(t)<=0)
        or issued.shape!=(n,)):
        raise ValueError("invalid chronological case identities")
    x,features=feature_matrix(p,q,bid,ask,volatility,distance,flow)
    groups={"asymmetric_residual":(0,1,2),
            "market_residual":tuple(range(7)),
            "market_btc_residual":tuple(range(len(features)))}
    names=("incumbent","v5",*groups)
    pooled={k:[] for k in names}
    masks={k:[] for k in names}
    val_indices=[]
    reports=[]
    for fit,cal,val in folds(n):
        values={"incumbent":q,"v5":p}
        f=dict(fit=len(fit),calibration=len(cal),validation=len(val),
               first_validation_ts_ns=int(t[val[0]]),
               last_validation_ts_ns=int(t[val[-1]]),
               converged={},max_logit_correction={},thresholds={},metrics={})
        for name,cols in groups.items():
            model=OffsetCorrection.fit(q[fit],x[fit][:,cols],y[fit])
            # Fit additive log-odds corrections to existing incumbent
            # probabilities, rather than train another directional classifier.
            corrected=model.predict(q,x[:,cols])
            values[name]=corrected
            # Measure the actual bounded logit increment without the
            # probability clipping in _logit at saturated endpoints.
            z=np.clip(model.scaler.transform(x[val][:,cols]),-8.,8.)
            delta=np.clip(z@model.weights+model.intercept,-model.limit,model.limit)
            f["max_logit_correction"][name]=float(np.max(np.abs(delta)))
            f["converged"][name]=bool(model.converged)
        for name,prob in values.items():
            threshold=select_threshold(prob[cal],np.ones(len(cal),dtype=bool),.4)
            mask=np.zeros(len(val),dtype=bool) if threshold is None else (
                np.maximum(prob[val],1-prob[val])>=threshold)
            pooled[name].extend(prob[val])
            masks[name].extend(mask)
            f["thresholds"][name]=threshold
            f["metrics"][name]=_metrics(y[val],prob[val])
        reports.append(f)
        val_indices.extend(val)
    idx=np.asarray(val_indices)
    labels=y[idx]
    pooled={k:np.asarray(v) for k,v in pooled.items()}
    masks={k:np.asarray(v,dtype=bool) for k,v in masks.items()}
    quotes={}
    for name in (*names,"incumbent_actual"):
        prob,mask=(q[idx],issued[idx]) if name=="incumbent_actual" else (pooled[name],masks[name])
        rows=[dict(actual="ABOVE" if label else "BELOW",
                   prediction=("ABOVE" if pp>=.5 else "BELOW") if selected else "SKIP",
                   bid=float(b) if np.isfinite(b) else None,
                   ask=float(a) if np.isfinite(a) else None)
              for label,pp,selected,b,a in zip(labels,prob,mask,bid[idx],ask[idx])]
        proxy=_quote_proxy(rows,"prediction",None)
        proxy["sensitivity_net_dollars"]={
            f"{cost:.3f}":proxy["gross_quote_proxy_dollars"]-cost*proxy["priced"]
            for cost in (.005,.01,.02,.03)}
        quotes[name]=proxy
    # Fixed subgroup diagnostics. Volatility cutoffs are fit only on the
    # first fitting block, not the evaluation outcomes or future volatility.
    first_fit=folds(n)[0][0]
    low,high=np.quantile(np.asarray(volatility)[first_fit],[1/3,2/3])
    v=np.asarray(volatility)[idx]
    buckets={"low_volatility":v<low,"medium_volatility":(v>=low)&(v<high),
             "high_volatility":v>=high,"incumbent_above":q[idx]>=.5,
             "incumbent_below":q[idx]<.5}
    subgroups={}
    for name,mask in buckets.items():
        subgroups[name]={"n":int(mask.sum()),"brier":{k:float(np.mean((prob[mask]-labels[mask])**2))
            if mask.any() else None for k,prob in pooled.items()}}
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,
                evaluated_markets=len(idx),input_markets=n,folds=reports,
                feature_groups={k:[features[i] for i in cols] for k,cols in groups.items()},
                pooled={k:_metrics(labels,v) for k,v in pooled.items()},
                common_69_gate={k:gate_metrics(labels,v,.69) for k,v in pooled.items()},
                common_90_gate={k:gate_metrics(labels,v,.9) for k,v in pooled.items()},
                frozen_coverage_policy={k:_decision_metrics(labels,v,masks[k]) for k,v in pooled.items()},
                matched_coverage={k:{f"{c:.2f}":matched_coverage(labels,v,c) for c in (.25,.4,.6)}
                                  for k,v in pooled.items()},
                paired_vs_incumbent={k:paired_block_delta(labels,v,q[idx]) for k,v in pooled.items()},
                paired_vs_v5={k:paired_block_delta(labels,v,p[idx]) for k,v in pooled.items()},
                volatility_cutoffs=[float(low),float(high)],subgroups=subgroups,
                quote_proxy=quotes)


def main():
    from .config import BootstrapSettings
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    args=parser.parse_args()
    rows,meta=load_saved_pairs(args.root,include_features=True)
    if len(rows)<400:
        result=dict(status="INSUFFICIENT_PAIRED_HISTORY",promotion_allowed=False)
    else:
        y,p,q,t,bid,ask,issued,vol,distance,flow,_=zip(*rows)
        result=run_experiment(y,p,q,t,bid=bid,ask=ask,volatility=vol,
                              distance=distance,flow=flow,issued=issued)
    result.update(meta,protected_lockbox_used=False,production_changed=False)
    print(json.dumps(result,indent=2,allow_nan=False))


if __name__=="__main__":
    main()
