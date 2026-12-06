"""Causal reference-path benchmark for archived 480-second forecasts.

BRTI is a composite reference and Binance is the recorded spot feed. Both
already contribute to the incumbent; this tests whether their recent paths
add predictive information beyond the checkpoint-only reference basis.
No external requests, raw-depth scans, production writes or promotion.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path

from .confidence_harness_480 import _artifact_path, _load
from .config import BootstrapSettings
from .current_history import decision
from .independent_depth_480 import fit_predict, target, _matched
from .joint_momentum import finite, mid
from .joint_momentum_v2 import fresh
from .market_residual_480 import _metrics, _paired_interval, folds
from .momentum_replay import read_rows
from .regime_experts_480 import _brier, _net
from .regime_reliability_480 import load_rows

NS = 10**9
WINDOW = 33
FEATURES = (
    "reference_log_basis_bps", "basis_change_5s_bps",
    "basis_change_15s_bps", "basis_change_30s_bps",
    "binance_return_5s_bps", "binance_return_15s_bps",
    "brti_return_5s_bps", "kalshi_mid_change_15s",
)
SOURCES = (("btc_reference","binance_source_ts_ns"),
           ("brti_value","brti_source_ts_ns"))


def _valid(row,record,model_hash,fusion_hash,epoch):
    if not isinstance(record.get("feed_quality"),dict):
        return False
    if (not fresh(record,row.ticker)
            or record.get("model_hash")!=model_hash
            or record.get("fusion_hash")!=fusion_hash
            or record.get("market_stream_epoch")!=epoch):
        return False
    t=record["prediction_ts_ns"]
    for price,stamp in SOURCES:
        v=record.get(price)
        s=record.get(stamp)
        if not finite(v) or v<=0 or type(s) is not int or not 0<=t-s<=3*NS:
            return False
    return True


def _log_change(new,old):
    return 10000*(math.log(new)-math.log(old))


def _basis(record):
    return _log_change(record["brti_value"],record["btc_reference"])


def extract(row,records,model_hash,fusion_hash):
    """Reject ambiguous paths; use only previously recorded fresh observations."""
    history=sorted((r for r in records
                    if r.get("market_ticker")==row.ticker
                    and type(r.get("prediction_ts_ns")) is int
                    and row.ts-WINDOW*NS<=r["prediction_ts_ns"]<=row.ts),
                   key=lambda r:r["prediction_ts_ns"])
    if not history or target(row,history[-1],model_hash,fusion_hash) is None:
        return None
    epoch=history[-1].get("market_stream_epoch")
    if not all(_valid(row,r,model_hash,fusion_hash,epoch) for r in history):
        return None
    for a,b in zip(history,history[1:]):
        if not 0<b["prediction_ts_ns"]-a["prediction_ts_ns"]<=3*NS:
            return None
        for price,stamp in SOURCES:
            if b[stamp]<a[stamp] or (b[stamp]==a[stamp] and b[price]!=a[price]):
                return None
    current=history[-1]
    anchors={h:next((r for r in reversed(history[:-1])
                      if h*NS<=row.ts-r["prediction_ts_ns"]<=(h+3)*NS),None)
             for h in (5,15,30)}
    if any(r is None for r in anchors.values()):
        return None
    # Reject a window without actual source advancement at its anchors.
    if any(r[stamp]>=current[stamp] for r in anchors.values() for _,stamp in SOURCES):
        return None
    base=_basis(current)
    values=[base]+[base-_basis(anchors[h]) for h in (5,15,30)]
    values.extend([
        _log_change(current["btc_reference"],anchors[5]["btc_reference"]),
        _log_change(current["btc_reference"],anchors[15]["btc_reference"]),
        _log_change(current["brti_value"],anchors[5]["brti_value"]),
        mid(current)-mid(anchors[15]),
    ])
    return values if all(math.isfinite(v) for v in values) else None


def collect(rows,records,model_hash,fusion_hash):
    # Retain only the short pre-checkpoint path of each eligible final. Do not
    # accumulate days of unrelated prediction logs or scan full-depth files.
    index={r.ticker:r for r in rows}
    if len(index)!=len(rows):
        raise ValueError("duplicate eligible market")
    paths=defaultdict(list)
    count=0
    for rec in records:
        count+=1
        r=index.get(rec["market_ticker"])
        if r is not None and r.ts-WINDOW*NS<=rec["prediction_ts_ns"]<=r.ts:
            paths[r.ticker].append(rec)
    subset,vectors=[],[]
    audit=Counter(prediction_records_scanned=count)
    for r in rows:
        path=paths[r.ticker]
        exact=[x for x in path if x["prediction_ts_ns"]==r.ts]
        if len(exact)!=1:
            audit["missing_or_ambiguous_checkpoint"]+=1
            continue
        if target(r,exact[0],model_hash,fusion_hash) is None:
            audit["invalid_checkpoint"]+=1
            continue
        audit["exact_checkpoints"]+=1
        v=extract(r,path,model_hash,fusion_hash)
        if v is None:
            audit["invalid_or_incomplete_reference_path"]+=1
            continue
        subset.append(r)
        vectors.append(v)
    audit["matched_markets"]=len(subset)
    return subset,vectors,dict(audit)


def evaluate(rows,vectors):
    if len(rows)!=len(vectors) or len({r.ticker for r in rows})!=len(rows):
        raise ValueError("invalid matched lead-lag cohort")
    if any(b.ts<=a.ts for a,b in zip(rows,rows[1:])):
        raise ValueError("nonchronological cohort")
    if any(len(v)!=len(FEATURES) or not all(finite(x) for x in v) for v in vectors):
        raise ValueError("invalid reference vectors")
    data={r.ticker:v for r,v in zip(rows,vectors)}
    report=dict(status="INSUFFICIENT_MATCHED_LEADLAG_HISTORY",markets=0,folds=[])
    all_rows=[]
    names=("incumbent","static","dynamic","selected")
    pooled={k:[] for k in names}
    matched={k:[] for k in names}
    count=0
    for fit,cal,test in folds(rows):
        fx,cx,tx=[[data[r.ticker] for r in part] for part in (fit,cal,test)]
        def static(x):
            return [[v[0]]+[0.]*(len(FEATURES)-1) for v in x]
        pc=[r.incumbent for r in cal]
        sc=fit_predict(fit,static(fx),cal,static(cx),True)
        dc=fit_predict(fit,fx,cal,cx,True)
        gain=_brier(cal,pc)-_brier(cal,dc)
        extra=_brier(cal,sc)-_brier(cal,dc)
        net=sum(_net(r,q)-_net(r,p) for r,p,q in zip(cal,pc,dc))
        active=gain>1e-12 and extra>1e-12 and net>=-1e-9
        p=[r.incumbent for r in test]
        s=fit_predict(fit,static(fx),test,static(tx),True)
        d=fit_predict(fit,fx,test,tx,True)
        pred=dict(incumbent=p,static=s,dynamic=d,selected=d if active else p)
        n=sum(decision(r.incumbent,r.risk)!="SKIP" for r in test)
        block=dict(start_ns=test[0].ts,end_ns=test[-1].ts,fit=len(fit),cal=len(cal),
                   active=active,calibration=dict(brier_gain=gain,
                      incremental_brier_gain=extra,quoted_net_gain=net),
                   prediction_sha256=hashlib.sha256(json.dumps(pred,allow_nan=False).encode()).hexdigest(),
                   metrics={},matched={})
        for name,q in pred.items():
            block["metrics"][name]=_metrics(test,q)
            stats,hits=_matched(test,q,n)
            block["matched"][name]=stats
            pooled[name].extend(q)
            matched[name].extend(hits)
        count+=n
        all_rows.extend(test)
        report["folds"].append(block)
    if not all_rows:
        return report
    p=pooled["incumbent"]
    report.update(status="HISTORICAL_DEVELOPMENT",markets=len(all_rows),
        pooled={k:_metrics(all_rows,q) for k,q in pooled.items()},
        matched={k:dict(qualified=count,correct=sum(h),wrong=count-sum(h),
                        accuracy=sum(h)/count if count else None,coverage=count/len(all_rows))
                 for k,h in matched.items()},
        active_blocks=sum(f["active"] for f in report["folds"]),
        paired={k:dict(
            brier_reduction=_paired_interval([(r.y-a)**2-(r.y-b)**2 for r,a,b in zip(all_rows,p,q)]),
            quoted_net_gain_per_market=_paired_interval([_net(r,b)-_net(r,a) for r,a,b in zip(all_rows,p,q)]),
            matched_correct_gain=_paired_interval([b-a for a,b in zip(matched["incumbent"],matched[k])]))
                for k,q in pooled.items() if k!="incumbent"},
        dynamic_vs_static_brier_reduction=_paired_interval([
            (r.y-a)**2-(r.y-b)**2 for r,a,b in zip(all_rows,pooled["static"],pooled["dynamic"])]))
    return report


def run(root,artifact,audit_only=False):
    root=Path(root)
    frozen=_load(_artifact_path(root,artifact))
    rows,counts=load_rows(root,frozen)
    # Include preceding UTC day for checkpoints within 33s of midnight.
    days=sorted({datetime.fromtimestamp(ts//NS,timezone.utc).date().isoformat()
                 for r in rows for ts in (r.ts-WINDOW*NS,r.ts)})
    paths=[root/"predictions"/day/"predictions.jsonl" for day in days]
    paths=[p for p in paths if p.is_file()]
    records=(r for path in paths for r in read_rows(path))
    subset,vectors,audit=collect(rows,records,frozen["model_hash"],frozen["fusion_hash"])
    report=dict(artifact_sha256=frozen["sha256"],exclusive_cutoff_ns=frozen["development"]["first_validation_checkpoint_ns"],
                historical_base=len(rows),counts=dict(counts),prediction_files=len(paths),
                path_audit=audit,matched_markets=len(subset),minimum_history=360,
                coverage=len(subset)/len(rows) if rows else None,features=list(FEATURES),
                scenario="Historical development on the frozen cohort. BRTI composite and Binance BTCUSDT are existing inputs; temporal path ablation, not a new venue or proof of causality. USD/USDT basis is not a pure price-discovery signal. Archived log timestamps are not independent network receipt verification. Quote fees/friction estimated; fills unverified. No promotion.")
    return dict(report,status="AUDIT_ONLY") if audit_only else dict(report,**evaluate(subset,vectors))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact",type=Path,required=True)
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--audit-only",action="store_true")
    args=parser.parse_args()
    print(json.dumps(run(args.root,args.artifact,args.audit_only),indent=2,allow_nan=False))
