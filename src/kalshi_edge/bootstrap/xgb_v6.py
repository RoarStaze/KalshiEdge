"""V6: paired historical ensemble research on immutable saved live evidence."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

import numpy as np

from .platonic import _logit, _sigmoid, _metrics
from .platonic_v2 import _paired_inputs, matched_coverage, paired_block_delta
from .xgb_v4 import gate_metrics
from .xgb_v5 import FILENAME, load_frozen, _policy, _quote_proxy
from .xgb_v5_historical import replay_frozen


def folds(n):
    """Three expanding fits, a separate calibration window, then validation."""
    if n<400:
        raise ValueError("at least 400 paired chronological cases required")
    start=n//2
    edges=np.linspace(start,n,4,dtype=int)
    width=max(50,n//8)
    return [(np.arange(0,a-width-8),np.arange(a-width-4,a-4),np.arange(a,b))
            for a,b in zip(edges[:-1],edges[1:])]


def fit_weight(y,p,q):
    """Convex probability blend; weights selected on earlier cases only."""
    y,p,q=_paired_inputs(y,p,q)
    grid=np.linspace(0,1,21)
    return float(min(grid,key=lambda w:(float(np.mean((w*p+(1-w)*q-y)**2)),w)))


def select_threshold(p,allowed,coverage):
    p=np.asarray(p,dtype=float)
    allowed=np.asarray(allowed,dtype=bool)
    if (p.ndim!=1 or allowed.shape!=p.shape or not len(p) or
        not np.isfinite(p).all() or np.any((p<0)|(p>1)) or not 0<coverage<=1):
        raise ValueError("invalid calibration inputs")
    confidence=np.maximum(p,1-p)
    candidates=np.sort(confidence[allowed & (confidence>=.69)])[::-1]
    if not len(candidates):
        return None
    count=max(1,int(np.floor(len(p)*coverage)))
    return float(candidates[min(count,len(candidates))-1])


def _decision_metrics(y,p,mask):
    n=int(mask.sum())
    k=int(np.sum(mask & ((p>=.5)==y)))
    return dict(qualified=n,correct=k,wrong=n-k,coverage=n/len(y),
                accuracy=k/n if n else None)


def run_experiment(y,p,q,timestamps,*,bid=None,ask=None,incumbent_issued=None):
    from sklearn.linear_model import LogisticRegression
    y,p,q=_paired_inputs(y,p,q)
    t=np.asarray(timestamps)
    n=len(y)
    if t.shape!=(n,) or not np.isfinite(t).all() or np.any(np.diff(t)<=0):
        raise ValueError("strictly increasing market timestamps required")
    bid=np.full(n,np.nan) if bid is None else np.asarray(bid,dtype=float)
    ask=np.full(n,np.nan) if ask is None else np.asarray(ask,dtype=float)
    issued=np.zeros(n,dtype=bool) if incumbent_issued is None else np.asarray(incumbent_issued,dtype=bool)
    if bid.shape!=(n,) or ask.shape!=(n,) or issued.shape!=(n,):
        raise ValueError("quote or actual policy shape mismatch")
    names=("incumbent","v5","equal_blend","fitted_blend","calibrated_blend","agreement_blend")
    pooled={k:[] for k in names}
    masks={k:[] for k in names}
    validation=[]
    reports=[]
    agree=(p>=.5)==(q>=.5)
    for fit,cal,val in folds(n):
        weight=fit_weight(y[fit],p[fit],q[fit])
        blend=weight*p+(1-weight)*q
        # Fit a regularized sigmoid using earlier blend predictions. Gate
        # calibration is separate; never select weights from validation.
        if len(np.unique(y[fit]))==2:
            calibrator=LogisticRegression(C=.1,max_iter=500).fit(_logit(blend[fit]).reshape(-1,1),y[fit])
            calibrated=calibrator.predict_proba(_logit(blend).reshape(-1,1))[:,1]
        else:
            calibrated=blend.copy()
        values=dict(incumbent=q,v5=p,equal_blend=(p+q)/2,
                    fitted_blend=blend,calibrated_blend=calibrated,agreement_blend=blend)
        f=dict(fit=len(fit),calibration=len(cal),validation=len(val),candidate_weight=weight,
               first_validation_ts_ns=int(t[val[0]]),last_validation_ts_ns=int(t[val[-1]]),
               metrics={},thresholds={},gate_metrics={})
        for name,prob in values.items():
            allowed=agree if name=="agreement_blend" else np.ones(n,dtype=bool)
            threshold=select_threshold(prob[cal],allowed[cal],.40)
            mask=np.zeros(len(val),dtype=bool) if threshold is None else (
                allowed[val] & (np.maximum(prob[val],1-prob[val])>=threshold))
            pooled[name].extend(prob[val])
            masks[name].extend(mask)
            f["thresholds"][name]=threshold
            f["metrics"][name]=_metrics(y[val],prob[val])
            f["gate_metrics"][name]=_decision_metrics(y[val],prob[val],mask)
        validation.extend(val)
        reports.append(f)
    idx=np.asarray(validation)
    labels=y[idx]
    pooled={k:np.asarray(v) for k,v in pooled.items()}
    masks={k:np.asarray(v,dtype=bool) for k,v in masks.items()}
    frozen={k:_decision_metrics(labels,v,masks[k]) for k,v in pooled.items()}
    quotes={}
    for name in (*names,"incumbent_actual","incumbent_90","v5_90"):
        if name=="incumbent_actual":
            v,mask=q[idx],issued[idx]
        elif name in ("incumbent_90","v5_90"):
            v=q[idx] if name=="incumbent_90" else p[idx]
            mask=np.maximum(v,1-v)>=.9
        else:
            v,mask=pooled[name],masks[name]
        side=np.where(v>=.5,"ABOVE","BELOW")
        rows=[dict(actual="ABOVE" if label else "BELOW",
                   prediction=str(s) if chosen else "SKIP",
                   bid=float(b) if np.isfinite(b) else None,
                   ask=float(a) if np.isfinite(a) else None)
              for label,s,chosen,b,a in zip(labels,side,mask,bid[idx],ask[idx])]
        gross=_quote_proxy(rows,"prediction",None)
        gross["sensitivity_net_dollars"]={
            f"{cost:.3f}":gross["gross_quote_proxy_dollars"]-cost*gross["priced"]
            for cost in (.005,.01,.02,.03)}
        quotes[name]=gross
    d=np.abs(p[idx]-q[idx])
    def bucket(mask):
        count=int(mask.sum())
        return dict(n=count,incumbent_accuracy=float(np.mean((q[idx][mask]>=.5)==labels[mask])) if count else None,
                    v5_accuracy=float(np.mean((p[idx][mask]>=.5)==labels[mask])) if count else None,
                    mean_disagreement=float(d[mask].mean()) if count else None)
    # Agreement blend shares the same probability forecast as fitted_blend.
    # Its distinct treatment is ONLY a policy ablation, not a new probability model.
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,
                evaluated_markets=len(idx),input_markets=n,folds=reports,
                pooled={k:_metrics(labels,v) for k,v in pooled.items()},
                common_69_gate={k:gate_metrics(labels,v,.69) for k,v in pooled.items()},
                common_90_gate={k:gate_metrics(labels,v,.9) for k,v in pooled.items()},
                frozen_coverage_policy=frozen,
                incumbent_actual_policy=_decision_metrics(labels,q[idx],issued[idx]),
                matched_coverage={k:{f"{c:.2f}":matched_coverage(labels,v,c) for c in (.25,.4,.6)}
                                  for k,v in pooled.items()},
                paired_vs_incumbent={k:paired_block_delta(labels,v,q[idx]) for k,v in pooled.items()},
                paired_vs_v5={k:paired_block_delta(labels,v,p[idx]) for k,v in pooled.items()},
                disagreement=dict(same_direction=bucket(agree[idx]),opposite_direction=bucket(~agree[idx]),
                                  below_5pp=bucket(d<.05),above_10pp=bucket(d>=.10)),
                quote_proxy=quotes)


def load_saved_pairs(root,*,include_features=False):
    """Use only post-dataset, pre-freeze, settled immutable saved checkpoints."""
    from .live import load_default_bundle
    from .final_history import _forecasts,_load_saved_settlement,_close_ns
    from .forward_feature_evidence_480 import load_forward_snapshot
    from .features import derive_causal_interactions
    from .types import FeatureRow

    root=Path(root).resolve()
    frozen=load_frozen(root/FILENAME)
    bundle=load_default_bundle(root)
    m=frozen.metadata
    records=[]
    counts=Counter()
    for final in reversed(_forecasts(root)):
        if (final.checkpoint_seconds!=480 or not m["trained_through_ns"]<final.scheduled_ts_ns<m["frozen_at_ns"]):
            continue
        counts["eligible_finals"]+=1
        if final.model_hash!=bundle.bundle_sha256 or final.p_yes is None:
            counts["different_bundle_or_missing_probability"]+=1
            continue
        if final.forecast!="SKIP" and final.forecast!=("ABOVE" if final.p_yes>=.5 else "BELOW"):
            counts["inconsistent_incumbent_direction"]+=1
            continue
        try:
            snapshot=load_forward_snapshot(root,final)
            if snapshot.status!="FEATURES_OK":
                raise ValueError("features unavailable")
            outcome=_load_saved_settlement(root,final)
            if outcome is None:
                counts["pending"]+=1
                continue
            if outcome.fetched_ts_ns<_close_ns(final):
                raise ValueError("settlement predates close")
            row=FeatureRow(market_ticker=final.market_ticker,market_date=None,
                           split_group_id=final.market_ticker,checkpoint_ts_ns=snapshot.prediction_ts_ns,
                           label_yes=int(outcome.result=="yes"),
                           features={**snapshot.features,**derive_causal_interactions(snapshot.features)},
                           source_max_ts_ns=snapshot.source_max_ts_ns)
            p=float(replay_frozen(frozen,[row])[0])
        except (OSError,ValueError,KeyError,TypeError):
            counts["invalid_or_missing_evidence"]+=1
            continue
        extras=()
        if include_features:
            required=("btc_realized_vol_60s","btc_distance_bps","btc_taker_buy_imbalance_60s")
            if any(k not in row.features or not np.isfinite(row.features[k]) for k in required):
                counts["missing_residual_features"]+=1
                continue
            extras=tuple(float(row.features[k]) for k in required)
        records.append((row.label_yes,p,final.p_yes,final.scheduled_ts_ns,
                        final.kalshi_yes_bid,final.kalshi_yes_ask,final.forecast!="SKIP",
                        *extras,final.fusion_hash or "NONE"))
    # Refuse mixing different incumbent fusion policies in a single benchmark.
    identities=Counter(r[-1] for r in records)
    if len(identities)>1:
        newest=records[-1][-1]
        counts["other_fusion_identity_excluded"]=sum(r[-1]!=newest for r in records)
        records=[r for r in records if r[-1]==newest]
    counts["paired_settled"]=len(records)
    return records,dict(counts=dict(counts),candidate_sha256=m["sha256"],
                        incumbent_sha256=bundle.bundle_sha256,fusion_identities=dict(identities),
                        selected_fusion_identity=records[-1][-1] if records else None)


def main():
    from .config import BootstrapSettings
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    args=parser.parse_args()
    rows,metadata=load_saved_pairs(args.root)
    if len(rows)<400:
        result=dict(status="INSUFFICIENT_PAIRED_HISTORY",promotion_allowed=False)
    else:
        y,p,q,t,bid,ask,issued,_=zip(*rows)
        result=run_experiment(y,p,q,t,bid=bid,ask=ask,incumbent_issued=issued)
    result.update(metadata,protected_lockbox_used=False,production_changed=False)
    print(json.dumps(result,indent=2,allow_nan=False))


if __name__=="__main__":
    main()
