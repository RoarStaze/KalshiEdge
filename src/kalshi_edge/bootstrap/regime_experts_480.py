"""Conservative, validation-gated regime specialists for saved live BTC forecasts.

Development-only; consumes the existing frozen historical cutoff and protected
window exclusions. Neither writes a model nor changes production decisions.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import median

from .confidence_harness_480 import _artifact_path, _load
from .config import BootstrapSettings
from .current_history import decision
from .market_residual_480 import _entry_cost, _paired_interval, folds
from .regime_reliability_480 import allowed, load_rows, _correct, _fixed, _gate, _matched

NAMES = ("high_vol", "low_vol", "near_strike", "far_strike", "market_disagreement")
MIN_FIT = 40
MIN_CAL = 16
SHRINK = 50
MAX_RESIDUAL = .08
MAX_WEIGHT = .5


def _groups(row, sigma_cut):
    # Distance in approximate closing-window standard deviations. Use only
    # checkpoint information; this is a regime feature, not a forecast.
    z = abs(row.log_distance) / (row.sigma * math.sqrt(440))
    gap = abs(row.incumbent - (row.bid + row.ask)/2)
    return (
        "high_vol" if row.sigma >= sigma_cut else "low_vol",
        "near_strike" if z <= 1 else "far_strike",
    ) + (("market_disagreement",) if gap >= .05 else ())


def _adjust(row, delta):
    p = row.incumbent
    if not allowed(row) or p == .5 or delta == 0:
        return p
    confidence = min(1., max(.5, max(p, 1-p) + delta))
    return confidence if p > .5 else 1-confidence


def predict(policy, rows):
    active = policy["active"]
    out = []
    for row in rows:
        if not active or not allowed(row) or row.incumbent == .5:
            out.append(row.incumbent)
            continue
        experts = [active[name] for name in _groups(row, policy["sigma_cut"])
                   if name in active]
        weight = sum(e["validation_gain"] for e in experts)
        delta = (MAX_WEIGHT * sum(e["delta"]*e["validation_gain"] for e in experts)
                 / weight if weight > 0 else 0.)
        out.append(_adjust(row, delta))
    return out


def _brier(rows, probs):
    return sum((r.y-p)**2 for r,p in zip(rows, probs, strict=True))/len(rows)


def _net(row, p):
    side = decision(p, row.risk)
    cost = _entry_cost(row, p, side)
    return 0. if cost is None else float(int(bool(row.y) == (side == "ABOVE")) - cost)


def fit_policy(fit, cal):
    eligible = [r for r in fit if allowed(r) and r.incumbent != .5]
    validation = [r for r in cal if allowed(r) and r.incumbent != .5]
    policy = dict(sigma_cut=None, active={}, diagnostics={},
                  status="INSUFFICIENT_EVIDENCE")
    if len(eligible) < MIN_FIT or len(validation) < MIN_CAL:
        return policy
    if max(r.receipt for r in fit) >= min(r.ts for r in cal):
        raise ValueError("fit labels must predate calibration")
    cut = median(r.sigma for r in eligible)
    policy["sigma_cut"] = cut
    for name in NAMES:
        prior = [r for r in eligible if name in _groups(r, cut)]
        later = [r for r in validation if name in _groups(r, cut)]
        info = dict(fit_count=len(prior), cal_count=len(later))
        policy["diagnostics"][name] = info
        if len(prior) < MIN_FIT or len(later) < MIN_CAL:
            info["status"] = "INSUFFICIENT_EVIDENCE"
            continue
        raw = sum(_correct(r)-max(r.incumbent, 1-r.incumbent) for r in prior)
        delta = min(MAX_RESIDUAL, max(-MAX_RESIDUAL, raw/(len(prior)+SHRINK)))
        gain = _brier(later, [r.incumbent for r in later]) - _brier(
            later, [_adjust(r, MAX_WEIGHT*delta) for r in later])
        info.update(delta=delta, validation_gain=gain)
        if gain > 1e-12:
            info["status"] = "VALIDATED"
            policy["active"][name] = dict(delta=delta, validation_gain=gain)
        else:
            info["status"] = "REJECTED"
    if not policy["active"]:
        policy["status"] = "NO_VALIDATED_SPECIALIST"
        return policy
    # Check the combination on the same earlier calibration partition. A
    # rejected blend restores the incumbent exactly, including all gates.
    base = [r.incumbent for r in cal]
    candidate = predict(policy, cal)
    gain = _brier(cal, base) - _brier(cal, candidate)
    net_gain = sum(_net(r,q)-_net(r,p) for r,p,q in zip(cal,base,candidate))
    policy.update(validation_blend_brier_gain=gain, validation_blend_net_gain=net_gain)
    if gain <= 1e-12 or net_gain < -1e-9:
        policy["active"] = {}
        policy["status"] = "BLEND_REJECTED"
    else:
        policy["status"] = "VALIDATED_BLEND"
    return policy


def evaluate(rows):
    report = dict(status="INSUFFICIENT_MATCHED_HISTORY", markets=0, folds=[])
    all_rows, baseline, candidate = [], [], []
    selected_base, selected_expert = set(), set()
    paired_correct, paired_brier, paired_net = [], [], []
    for fit, cal, test in folds(rows):
        policy = fit_policy(fit, cal)
        p = [r.incumbent for r in test]
        q = predict(policy, test)
        n = sum(decision(r.incumbent,r.risk) != "SKIP" for r in test)
        bs = _matched(test,[max(v,1-v) for v in p],n)
        es = _matched(test,[max(v,1-v) for v in q],n)
        offset = len(all_rows)
        selected_base.update(offset+i for i in bs)
        selected_expert.update(offset+i for i in es)
        paired_correct.extend(_correct(r)*(int(i in es)-int(i in bs))
                              for i,r in enumerate(test))
        paired_brier.extend((r.y-v)**2-(r.y-w)**2 for r,v,w in zip(test,p,q))
        paired_net.extend(_net(r,w)-_net(r,v) for r,v,w in zip(test,p,q))
        report["folds"].append(dict(
            start_ns=test[0].ts, end_ns=test[-1].ts, fit=len(fit), cal=len(cal),
            policy=policy, changed=sum(v!=w for v,w in zip(p,q)),
            prediction_sha256=hashlib.sha256(json.dumps(q, allow_nan=False).encode()).hexdigest(),
            incumbent_matched=_gate(test,bs), expert_matched=_gate(test,es),
            incumbent=_fixed(test,p), expert=_fixed(test,q)))
        all_rows.extend(test)
        baseline.extend(p)
        candidate.extend(q)
    if all_rows:
        report.update(status="HISTORICAL_DEVELOPMENT", markets=len(all_rows),
                      pooled=dict(incumbent=_fixed(all_rows,baseline),
                                  expert=_fixed(all_rows,candidate),
                                  incumbent_matched=_gate(all_rows,selected_base),
                                  expert_matched=_gate(all_rows,selected_expert),
                                  changed=sum(p!=q for p,q in zip(baseline,candidate)),
                                  validated_blocks=sum(bool(f["policy"]["active"]) for f in report["folds"]),
                                  paired_correct_gain=_paired_interval(paired_correct),
                                  paired_brier_reduction=_paired_interval(paired_brier),
                                  paired_quoted_net_gain_per_market=_paired_interval(paired_net)))
    return report


def run(root, artifact):
    frozen = _load(_artifact_path(root, artifact))
    rows, counts = load_rows(root,frozen)
    return dict(artifact_sha256=frozen["sha256"], matched=len(rows), counts=dict(counts),
                exclusive_cutoff_ns=frozen["development"]["first_validation_checkpoint_ns"],
                scenario="Exploratory development only; matched coverage is descriptive. Quote scenario uses estimated fees and one cent friction; depth, quote freshness and fills unverified. No promotion.",
                **evaluate(rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=BootstrapSettings().bootstrap_dir)
    args = parser.parse_args()
    print(json.dumps(run(args.root,args.artifact),indent=2,allow_nan=False))
