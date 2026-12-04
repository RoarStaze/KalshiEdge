"""Read-only temporal reliability replay for immutable live BTC480 forecasts.

Half-life selection is frozen before each outer block. Within a block, only
previous checkpoint labels received before the embargo may update the state.
This is prequential historical development, not a frozen prospective test.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

from .confidence_harness_480 import _artifact_path, _load
from .config import BootstrapSettings
from .current_history import decision
from .market_residual_480 import EMBARGO_NS, _paired_interval, folds
from .regime_experts_480 import _brier, _net
from .regime_reliability_480 import allowed, load_rows, _correct, _fixed, _gate, _matched

HALF_LIVES = (24, 72)
HOUR_NS = 3600 * 10**9
MIN_COUNT = 24
MIN_WEIGHT = 12.
SHRINK = 50.
MAX_ADJUSTMENT = .04


def forecast(row, history, half_life):
    """Return adjusted probability, evidence count, decayed sample weight."""
    if half_life is None or not allowed(row) or row.incumbent == .5:
        return row.incumbent, 0, 0.
    if half_life not in HALF_LIVES:
        raise ValueError("unsupported temporal half-life")
    count, mass, total = 0, 0., 0.
    for prior in history:
        # A delayed receipt cannot backfill evidence into an earlier prediction.
        # Decay from the original checkpoint rather than the arrival time.
        if not prior.ts < prior.receipt < row.ts-EMBARGO_NS:
            continue
        if prior.ticker == row.ticker or not allowed(prior) or prior.incumbent == .5:
            continue
        weight = math.exp2(-(row.ts-prior.ts)/(half_life*HOUR_NS))
        count += 1
        mass += weight
        total += weight * (_correct(prior)-max(prior.incumbent,1-prior.incumbent))
    if count < MIN_COUNT or mass < MIN_WEIGHT:
        return row.incumbent, count, mass
    delta = min(MAX_ADJUSTMENT,max(-MAX_ADJUSTMENT,.5*total/(mass+SHRINK)))
    if delta == 0.:
        return row.incumbent, count, mass
    p = (min(1.,max(.5,row.incumbent+delta)) if row.incumbent > .5
         else min(.5,max(0.,row.incumbent-delta)))
    return p, count, mass


def _replay(history, targets, half_life):
    # Earlier targets can enter subsequent state only after verified receipt.
    seen = list(history)
    values, counts, weights = [], [], []
    for row in targets:
        p,n,w = forecast(row,seen,half_life)
        values.append(p)
        counts.append(n)
        weights.append(w)
        seen.append(row)
    return values, counts, weights


def select(fit, cal):
    if not fit or not cal:
        return None, {}
    if max(r.receipt for r in fit) >= min(r.ts for r in cal):
        raise ValueError("fit receipts must precede calibration")
    baseline = [r.incumbent for r in cal]
    base_brier = _brier(cal,baseline)
    base_net = sum(_net(r,p) for r,p in zip(cal,baseline))
    best, best_gain, diagnostics = None, 1e-12, {}
    for half_life in HALF_LIVES:
        probs, counts, weights = _replay(fit,cal,half_life)
        gain = base_brier - _brier(cal,probs)
        net_gain = sum(_net(r,p) for r,p in zip(cal,probs))-base_net
        changed = sum(a!=b for a,b in zip(baseline,probs))
        diagnostics[str(half_life)] = dict(brier_gain=gain, quoted_net_gain=net_gain,
                                             changed=changed,
                                             evidence_ready=sum(n>=MIN_COUNT and w>=MIN_WEIGHT
                                                                for n,w in zip(counts,weights)))
        if gain > best_gain and net_gain >= -1e-9:
            best,best_gain = half_life,gain
    return best, diagnostics


def evaluate(rows):
    if any(b.ts <= a.ts for a,b in zip(rows,rows[1:])):
        raise ValueError("strictly chronological unique checkpoints required")
    if len({r.ticker for r in rows}) != len(rows):
        raise ValueError("duplicate market ticker")
    report = dict(status="INSUFFICIENT_MATCHED_HISTORY",markets=0,folds=[])
    all_rows,baseline,candidate = [],[],[]
    bs_all,cs_all = set(),set()
    paired_correct,paired_brier,paired_net = [],[],[]
    for fit,cal,test in folds(rows):
        selected,diagnostics = select(fit,cal)
        p = [r.incumbent for r in test]
        q,counts,weights = _replay(fit+cal,test,selected)
        n = sum(decision(r.incumbent,r.risk)!="SKIP" for r in test)
        bs = _matched(test,[max(v,1-v) for v in p],n)
        cs = _matched(test,[max(v,1-v) for v in q],n)
        offset = len(all_rows)
        bs_all.update(offset+i for i in bs)
        cs_all.update(offset+i for i in cs)
        paired_correct.extend(_correct(r)*(int(i in cs)-int(i in bs)) for i,r in enumerate(test))
        paired_brier.extend((r.y-v)**2-(r.y-w)**2 for r,v,w in zip(test,p,q))
        paired_net.extend(_net(r,w)-_net(r,v) for r,v,w in zip(test,p,q))
        report["folds"].append(dict(
            start_ns=test[0].ts,end_ns=test[-1].ts,fit=len(fit),cal=len(cal),
            selected_half_life_hours=selected,calibration=diagnostics,
            changed=sum(v!=w for v,w in zip(p,q)),
            evidence_ready=sum(n>=MIN_COUNT and w>=MIN_WEIGHT for n,w in zip(counts,weights)),
            prediction_sha256=hashlib.sha256(json.dumps(q,allow_nan=False).encode()).hexdigest(),
            incumbent=_fixed(test,p),temporal=_fixed(test,q),
            incumbent_matched=_gate(test,bs),temporal_matched=_gate(test,cs)))
        all_rows.extend(test)
        baseline.extend(p)
        candidate.extend(q)
    if all_rows:
        report.update(status="HISTORICAL_DEVELOPMENT",markets=len(all_rows),
                      pooled=dict(incumbent=_fixed(all_rows,baseline),
                                  temporal=_fixed(all_rows,candidate),
                                  incumbent_matched=_gate(all_rows,bs_all),
                                  temporal_matched=_gate(all_rows,cs_all),
                                  changed=sum(p!=q for p,q in zip(baseline,candidate)),
                                  active_blocks=sum(f["selected_half_life_hours"] is not None for f in report["folds"]),
                                  paired_correct_gain=_paired_interval(paired_correct),
                                  paired_brier_reduction=_paired_interval(paired_brier),
                                  paired_quoted_net_gain_per_market=_paired_interval(paired_net)))
    return report


def run(root,artifact):
    frozen = _load(_artifact_path(root,artifact))
    rows,counts = load_rows(root,frozen)
    return dict(artifact_sha256=frozen["sha256"],matched=len(rows),counts=dict(counts),
                exclusive_cutoff_ns=frozen["development"]["first_validation_checkpoint_ns"],
                scenario="Historical prequential development only. Earlier outer-test labels update state only after receipt plus 30-minute embargo. Half-life fixed per block; matched coverage descriptive. Quote scenario estimates fees and one cent friction; fills and depth unverified. No promotion.",
                **evaluate(rows))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact",type=Path,required=True)
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    args=parser.parse_args()
    print(json.dumps(run(args.root,args.artifact),indent=2,allow_nan=False))
