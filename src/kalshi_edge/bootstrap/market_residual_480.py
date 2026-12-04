"""Development-only benchmark of settlement information beyond the eight-minute Kalshi quote."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
import json
from pathlib import Path

import numpy as np
from scipy.optimize import minimize, minimize_scalar
from scipy.special import expit, logit
from xgboost import XGBClassifier

from .confidence_harness_480 import _artifact_path, _eligible_finals, _load
from .config import BootstrapSettings
from .current_history import decision
from .final_history import _close_ns, _load_saved_settlement
from .metrics import probability_metrics
from .settlement_challenger_480 import load_settlement_shadow
from ..trading.risk import taker_fee_reserve


@dataclass(frozen=True)
class Row:
    ts: int
    receipt: int
    bid: float
    ask: float
    structural: float
    incumbent: float
    risk: float | None
    y: int


def load_rows(root, frozen):
    end = frozen["development"]["first_validation_checkpoint_ns"]
    counts = Counter()
    rows = []
    for f in _eligible_finals(root, frozen["model_hash"], frozen["fusion_hash"]):
        if f.prediction_ts_ns >= end:
            continue
        counts["earlier_eligible_finals"] += 1
        bid, ask = f.kalshi_yes_bid, f.kalshi_yes_ask
        if bid is None or ask is None or not 0 < bid <= ask < 1:
            counts["missing_or_invalid_book"] += 1
            continue
        try:
            shadow = load_settlement_shadow(root, f)
        except FileNotFoundError:
            counts["missing_shadow"] += 1
            continue
        if shadow.status != "OK" or shadow.p_yes is None:
            counts["unavailable_structural_input"] += 1
            continue
        outcome = _load_saved_settlement(root, f)
        if outcome is None or not _close_ns(f) < outcome.fetched_ts_ns < end:
            counts["unavailable_settlement_at_cutoff"] += 1
            continue
        rows.append(Row(f.prediction_ts_ns, outcome.fetched_ts_ns, bid, ask, shadow.p_yes,
                        f.p_yes, f.coin_flip_risk_z, int(outcome.result == "yes")))
    return rows, counts


EMBARGO_NS = 30 * 60 * 10**9


def folds(rows):
    # End-align full 100-market tests. Purge delayed labels and separate the
    # 60 calibration markets from both fitting and outer scoring.
    for start in range(260 + (len(rows)-260) % 100, len(rows)-99, 100):
        test = rows[start:start+100]
        history = [r for r in rows[:start] if r.receipt < test[0].ts - EMBARGO_NS]
        if len(history) < 260:
            continue
        cal = history[-60:]
        fit = [r for r in history[:-60] if r.receipt < cal[0].ts - EMBARGO_NS]
        if len(fit) >= 200 and len({r.y for r in fit}) == 2 and len({r.y for r in cal}) == 2:
            yield fit, cal, test


def _matrix(rows):
    mid = np.array([(r.bid+r.ask)/2 for r in rows])
    market = logit(np.clip(mid, 1e-5, 1-1e-5))
    structure = logit(np.clip([r.structural for r in rows], 1e-5, 1-1e-5))
    return market, np.column_stack((np.ones(len(rows)), market,
                                    [r.ask-r.bid for r in rows], structure-market))


def predict(fit, cal, test):
    base, features = _matrix(fit)
    cal_base, cx = _matrix(cal)
    test_base, tx = _matrix(test)
    y = np.array([r.y for r in fit])
    cy = np.array([r.y for r in cal])
    result = dict(market=[(r.ask+r.bid)/2 for r in test], structural=[r.structural for r in test],
                  incumbent=[r.incumbent for r in test])

    def calibrated(cal_margin, test_margin):
        def loss(bias):
            z = cal_margin + bias
            return np.logaddexp(0, z).sum() - cy @ z + 2*bias*bias
        opt = minimize_scalar(loss, bounds=(-1.5, 1.5), method="bounded")
        if not opt.success:
            raise ValueError("calibration failed")
        return expit(test_margin + opt.x).tolist()

    for name, width in (("market_logistic", 3), ("residual_logistic", 4)):
        x = features[:, :width]
        def objective(w):
            z = base + x @ w
            return (np.logaddexp(0, z).sum() - y @ z + 5*(w @ w),
                    x.T @ (expit(z)-y) + 10*w)
        opt = minimize(objective, np.zeros(width), method="L-BFGS-B", jac=True)
        if not opt.success:
            raise ValueError("offset logistic fit failed")
        result[name] = calibrated(cal_base + cx[:, :width] @ opt.x, test_base + tx[:, :width] @ opt.x)
    tree = XGBClassifier(n_estimators=48, max_depth=2, learning_rate=.04, reg_lambda=10,
                         min_child_weight=8, n_jobs=1, tree_method="hist", random_state=0)
    tree.fit(features[:, 1:], y, base_margin=base)
    result["residual_tree"] = calibrated(
        tree.predict(cx[:, 1:], base_margin=cal_base, output_margin=True),
        tree.predict(tx[:, 1:], base_margin=test_base, output_margin=True))
    return result


def quote_scenario(rows, probs):
    entries = 0
    net = Decimal(0)
    for row, p in zip(rows, probs):
        side = decision(float(p), row.risk)
        if side == "SKIP":
            continue
        above = side == "ABOVE"
        ask = Decimal(str(row.ask)) if above else 1 - Decimal(str(row.bid))
        cost = ask + taker_fee_reserve(ask, Decimal(1)) + Decimal(".01")
        side_p = Decimal(str(p)) if above else 1 - Decimal(str(p))
        if side_p > cost:
            entries += 1
            net += int(bool(row.y) == above) - cost
    return dict(assumed_entries=entries, net_dollars=float(net), net_per_market=float(net)/len(rows))


def _metrics(rows, probs):
    y = [r.y for r in rows]
    metrics = probability_metrics(y, probs)
    sides = [decision(p,r.risk) for p,r in zip(probs,rows)]
    n = sum(s != "SKIP" for s in sides)
    wins = sum(s == ("ABOVE" if label else "BELOW") for s,label in zip(sides,y))
    return dict(accuracy=metrics.accuracy, brier=metrics.brier, log_loss=metrics.log_loss,
                qualified=n, gate_accuracy=wins/n if n else None, coverage=n/len(rows),
                quoted_scenario=quote_scenario(rows,probs))


def _paired_interval(deltas):
    # Resample consecutive observations (mean run 16 markets). Common indices
    # preserve the pairing. These are descriptive, unadjusted research intervals.
    values = np.asarray(deltas)
    rng = np.random.default_rng(480)
    index = rng.integers(len(values), size=1000)
    total = values[index].copy()
    for _ in range(1, len(values)):
        restart = rng.random(len(index)) < 1/16
        index = np.where(restart, rng.integers(len(values), size=len(index)), (index + 1) % len(values))
        total += values[index]
    return dict(mean=float(values.mean()), interval95=np.quantile(total/len(values), [.025,.975]).tolist())


def run(root, artifact):
    frozen = _load(_artifact_path(root,artifact))
    rows, counts = load_rows(root,frozen)
    report = dict(status="INSUFFICIENT_MATCHED_HISTORY", matched=len(rows), counts=dict(counts),
                  artifact_sha256=frozen["sha256"], exclusive_cutoff_ns=frozen["development"]["first_validation_checkpoint_ns"],
                  scenario="One contract at checkpoint ask; estimated fee reserve plus $0.01 friction. Quote age, depth and fills unverified.",
                  folds=[])
    pooled = {}
    scored = []
    for fit, cal, test in folds(rows):
        predictions = predict(fit, cal, test)
        report["folds"].append(dict(start_ns=test[0].ts, end_ns=test[-1].ts, fit=len(fit), calibration=len(cal),
                                    metrics={k:_metrics(test,p) for k,p in predictions.items()}))
        scored.extend(test)
        for k,p in predictions.items():
            pooled.setdefault(k,[]).extend(p)
    if scored:
        report.update(status="HISTORICAL_DEVELOPMENT", markets=len(scored),
                      pooled={k:_metrics(scored,p) for k,p in pooled.items()})
        y = np.array([r.y for r in scored])
        baseline = np.asarray(pooled["market_logistic"])
        report["brier_reduction_vs_market_logistic"] = {
            name: _paired_interval((baseline-y)**2 - (np.asarray(pooled[name])-y)**2)
            for name in ("residual_logistic", "residual_tree", "incumbent")}
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", required=True, type=Path)
    parser.add_argument("--root", type=Path, default=BootstrapSettings().bootstrap_dir)
    args = parser.parse_args()
    print(json.dumps(run(args.root,args.artifact), indent=2, allow_nan=False))
