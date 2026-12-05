"""Read-only checkpoint-aligned full-depth settlement research.

Reuse only complete recorded segments, never substitute synthetic depth or
query an exchange. Cohort selection depends on archived capture completeness;
results are exploratory conditional on available capture coverage.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, logit

from .confidence_harness_480 import _artifact_path, _load
from .config import BootstrapSettings
from .current_history import decision
from .joint_momentum import finite
from .joint_momentum_v2 import fresh
from .market_residual_480 import _metrics, _paired_interval, folds
from .momentum_depth import scan_captures
from .momentum_replay import read_rows
from .regime_experts_480 import _brier, _net
from .regime_reliability_480 import allowed, load_rows

FEATURES = (
    "depth_microprice_edge", "depth_imbalance_top3", "depth_imbalance_top10",
    "depth_weighted_imbalance", "depth_ofi_10", "depth_near_ofi_30",
    "depth_trade_imbalance_30", "depth_ofi_acceleration",
)
MAX_CHANGE = .08
RIDGE = 10.


def target(row, record, model_hash, fusion_hash):
    """Exact locked checkpoint, YES coordinates and verified log quote age."""
    if not isinstance(record.get("feed_quality"),dict):
        return None
    if (not fresh(record,row.ticker)
            or record.get("prediction_ts_ns") != row.ts
            or record.get("model_hash") != model_hash
            or record.get("fusion_hash") != fusion_hash
            or record.get("p_yes") != row.incumbent
            or record.get("kalshi_yes_bid") != row.bid
            or record.get("kalshi_yes_ask") != row.ask):
        return None
    return row.ticker,row.ts,dict(side=1,mid=(row.bid+row.ask)/2,
                               spread=row.ask-row.bid,
                               quote_age=record["feed_quality"]["kalshi_stale_seconds"])


def match_logs(rows, records, model_hash, fusion_hash):
    index = {(r.ticker,r.ts):i for i,r in enumerate(rows)}
    if len(index)!=len(rows):
        raise ValueError("duplicate locked checkpoint")
    found,seen,ambiguous = {},set(),set()
    audit = Counter()
    for record in records:
        key = record.get("market_ticker"),record.get("prediction_ts_ns")
        i = index.get(key)
        if i is None:
            continue
        if i in seen:
            ambiguous.add(i)
            found.pop(i,None)
            continue
        seen.add(i)
        value = target(rows[i],record,model_hash,fusion_hash)
        if value is not None:
            found[i]=value
        else:
            audit["invalid_prediction_log"]+=1
    audit["ambiguous_prediction_logs"]=len(ambiguous)
    audit["missing_prediction_logs"]=len(rows)-len(seen)
    audit["exact_prediction_logs"]=len(found)
    return found,dict(audit)


def depth_vector(features):
    values=[features.get(name) for name in FEATURES]
    if not all(finite(v) for v in values):
        return None
    return [float(v) for v in values]


def fit_predict(fit,fit_depth,test,test_depth,use_depth):
    """Fit a small regularized offset to frozen incumbent log odds."""
    x=np.asarray(fit_depth,dtype=float)
    tx=np.asarray(test_depth,dtype=float)
    if (x.shape!=(len(fit),len(FEATURES)) or tx.shape!=(len(test),len(FEATURES))
            or not np.isfinite(x).all() or not np.isfinite(tx).all()):
        raise ValueError("invalid depth matrix")
    if use_depth:
        center=x.mean(axis=0)
        scale=np.maximum(x.std(axis=0),1e-6)
        x=np.clip((x-center)/scale,-5,5)
        tx=np.clip((tx-center)/scale,-5,5)
    else:
        x=x[:,:0]
        tx=tx[:,:0]
    x=np.column_stack((np.ones(len(fit)),x))
    tx=np.column_stack((np.ones(len(test)),tx))
    p=np.array([r.incumbent for r in fit])
    tp=np.array([r.incumbent for r in test])
    base=logit(np.clip(p,1e-6,1-1e-6))
    tbase=logit(np.clip(tp,1e-6,1-1e-6))
    y=np.array([r.y for r in fit])
    def objective(w):
        z=base+x@w
        return (np.logaddexp(0,z).sum()-y@z+RIDGE*(w@w),
                x.T@(expit(z)-y)+2*RIDGE*w)
    opt=minimize(objective,np.zeros(x.shape[1]),jac=True,method="L-BFGS-B")
    if not opt.success or not np.isfinite(opt.x).all():
        raise ValueError("depth residual fit failed")
    q=np.clip(tp+np.clip(expit(tbase+tx@opt.x)-tp,-MAX_CHANGE,MAX_CHANGE),0,1)
    # Keep existing risk veto and do not turn a neutralized risk case into a call.
    return [float(v) if allowed(r) else r.incumbent for r,v in zip(test,q)]


def _matched(rows,p,count):
    order=sorted((i for i,r in enumerate(rows) if allowed(r)),
                 key=lambda i:(-abs(p[i]-.5),i))
    chosen=set(order[:count])
    hits=[int(i in chosen and p[i]!=.5 and ((p[i]>.5)==bool(r.y)))
          for i,r in enumerate(rows)]
    n=len(chosen)
    return dict(qualified=n,correct=sum(hits),wrong=n-sum(hits),
                accuracy=sum(hits)/n if n else None,coverage=n/len(rows)),hits


def evaluate(rows,depth):
    if len(rows)!=len(depth) or len({r.ticker for r in rows})!=len(rows):
        raise ValueError("invalid matched cohort")
    if any(b.ts<=a.ts for a,b in zip(rows,rows[1:])):
        raise ValueError("nonchronological matched cohort")
    report=dict(status="INSUFFICIENT_MATCHED_DEPTH_HISTORY",markets=0,folds=[])
    vectors={r.ticker:x for r,x in zip(rows,depth)}
    all_rows=[]
    pooled={k:[] for k in ("incumbent","control","depth","selected")}
    matched={k:[] for k in pooled}
    counts=[]
    for fit,cal,test in folds(rows):
        fx=[vectors[r.ticker] for r in fit]
        cx=[vectors[r.ticker] for r in cal]
        tx=[vectors[r.ticker] for r in test]
        base_cal=[r.incumbent for r in cal]
        control_cal=fit_predict(fit,fx,cal,cx,False)
        depth_cal=fit_predict(fit,fx,cal,cx,True)
        gain=_brier(cal,base_cal)-_brier(cal,depth_cal)
        incremental=_brier(cal,control_cal)-_brier(cal,depth_cal)
        net=sum(_net(r,q)-_net(r,p) for r,p,q in zip(cal,base_cal,depth_cal))
        active=gain>1e-12 and incremental>1e-12 and net>=-1e-9
        p=[r.incumbent for r in test]
        control=fit_predict(fit,fx,test,tx,False)
        candidate=fit_predict(fit,fx,test,tx,True)
        pred=dict(incumbent=p,control=control,depth=candidate,
                  selected=candidate if active else p)
        n=sum(decision(r.incumbent,r.risk)!="SKIP" for r in test)
        block=dict(start_ns=test[0].ts,end_ns=test[-1].ts,fit=len(fit),cal=len(cal),
                   active=active,calibration=dict(brier_gain=gain,
                       incremental_brier_gain=incremental,quoted_net_gain=net),
                   prediction_sha256=hashlib.sha256(json.dumps(pred,allow_nan=False).encode()).hexdigest(),
                   metrics={},matched={})
        for name,q in pred.items():
            block["metrics"][name]=_metrics(test,q)
            stats,hits=_matched(test,q,n)
            block["matched"][name]=stats
            pooled[name].extend(q)
            matched[name].extend(hits)
        counts.append(n)
        all_rows.extend(test)
        report["folds"].append(block)
    if not all_rows:
        return report
    p=pooled["incumbent"]
    n=sum(counts)
    report.update(status="HISTORICAL_DEVELOPMENT",markets=len(all_rows),
        pooled={k:_metrics(all_rows,q) for k,q in pooled.items()},
        matched={k:dict(qualified=n,correct=sum(h),wrong=n-sum(h),
                        accuracy=sum(h)/n if n else None,coverage=n/len(all_rows))
                 for k,h in matched.items()},
        active_blocks=sum(f["active"] for f in report["folds"]),
        paired={k:dict(
            brier_reduction=_paired_interval([(r.y-a)**2-(r.y-b)**2 for r,a,b in zip(all_rows,p,q)]),
            quoted_net_gain_per_market=_paired_interval([_net(r,b)-_net(r,a) for r,a,b in zip(all_rows,p,q)]),
            matched_correct_gain=_paired_interval([b-a for a,b in zip(matched["incumbent"],matched[k])]))
                for k,q in pooled.items() if k!="incumbent"})
    return report


def run(root,artifact,audit_only=False):
    root=Path(root)
    frozen=_load(_artifact_path(root,artifact))
    rows,counts=load_rows(root,frozen)
    days=sorted({datetime.fromtimestamp(r.ts/1e9,timezone.utc).date().isoformat() for r in rows})
    paths=[root/"predictions"/day/"predictions.jsonl" for day in days]
    paths=[p for p in paths if p.is_file()]
    records=(r for path in paths for r in read_rows(path))
    exact,log_audit=match_logs(rows,records,frozen["model_hash"],frozen["fusion_hash"])
    indices=sorted(exact)
    examples=[exact[i] for i in indices]
    captures,capture_audit=scan_captures(root,examples) if examples else ({},dict(matched_rows=0))
    subset,vectors=[],[]
    invalid=0
    for j in sorted(captures):
        v=depth_vector(captures[j])
        if v is None:
            invalid+=1
            continue
        subset.append(rows[indices[j]])
        vectors.append(v)
    report=dict(artifact_sha256=frozen["sha256"],exclusive_cutoff_ns=frozen["development"]["first_validation_checkpoint_ns"],
                historical_base=len(rows),counts=dict(counts),prediction_files=len(paths),
                log_audit=log_audit,capture_audit=capture_audit,invalid_depth_vectors=invalid,
                matched_depth_markets=len(subset),minimum_history=360,
                depth_coverage=len(subset)/len(rows) if rows else None,features=list(FEATURES),
                scenario="Archived development only. Complete-segment availability can select the cohort retrospectively; features use only pre-checkpoint receipts. No claim of new information versus every incumbent input; compare incremental depth against intercept control. Quote fees and one cent friction estimated; fills unverified. No promotion.")
    if audit_only:
        return dict(report,status="AUDIT_ONLY")
    return dict(report,**evaluate(subset,vectors))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact",type=Path,required=True)
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--audit-only",action="store_true")
    args=parser.parse_args()
    print(json.dumps(run(args.root,args.artifact,args.audit_only),indent=2,allow_nan=False))
