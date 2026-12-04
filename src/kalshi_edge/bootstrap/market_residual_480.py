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
    ticker: str = ""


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
                        f.p_yes, f.coin_flip_risk_z, int(outcome.result == "yes"), f.market_ticker))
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


def _entry_cost(row, p, side):
    if side == "SKIP":
        return None
    above = side == "ABOVE"
    ask = Decimal(str(row.ask)) if above else 1 - Decimal(str(row.bid))
    cost = ask + taker_fee_reserve(ask, Decimal(1)) + Decimal(".01")
    side_p = Decimal(str(p)) if above else 1 - Decimal(str(p))
    return cost if side_p > cost else None


def quote_scenario(rows, probs):
    entries = 0
    net = Decimal(0)
    for row, p in zip(rows, probs):
        side = decision(float(p), row.risk)
        cost = _entry_cost(row, p, side)
        if cost is not None:
            entries += 1
            net += int(bool(row.y) == (side == "ABOVE")) - cost
    return dict(assumed_entries=entries, net_dollars=float(net), net_per_market=float(net)/len(rows))


def _raw_side(p):
    return "ABOVE" if p > .5 else "BELOW" if p < .5 else "NEUTRAL"


def disagreements(rows, *, details=False):
    # Each market contributes to one bucket on each axis. Comparing the two
    # partitions separately avoids counting both a gate change and a side flip twice.
    groups = {}
    for axis, names in (("direction", ("same", "opposite", "neutral")),
                        ("gate", ("both_same", "both_opposite", "model_only", "market_only", "neither"))):
        groups[axis] = {name: dict(markets=0, model_direction_correct=0, market_direction_correct=0,
                                   model_issued_correct=0, market_issued_correct=0,
                                   assumed_entries=0, entry_wins=0, net_dollars=Decimal(0)) for name in names}
    changes = []
    for row in rows:
        mid = (row.bid + row.ask) / 2
        model_side, market_side = _raw_side(row.incumbent), _raw_side(mid)
        model_call, market_call = decision(row.incumbent, row.risk), decision(mid, row.risk)
        actual = "ABOVE" if row.y else "BELOW"
        direction = "same" if model_side == market_side else "opposite"
        if "NEUTRAL" in (model_side, market_side):
            direction = "neutral"
        if model_call == "SKIP":
            gate = "neither" if market_call == "SKIP" else "market_only"
        elif market_call == "SKIP":
            gate = "model_only"
        else:
            gate = "both_same" if model_call == market_call else "both_opposite"
        cost = _entry_cost(row, row.incumbent, model_call)
        net = None if cost is None else int(model_call == actual) - cost
        for group in (groups["direction"][direction], groups["gate"][gate]):
            group["markets"] += 1
            group["model_direction_correct"] += model_side == actual
            group["market_direction_correct"] += market_side == actual
            group["model_issued_correct"] += model_call == actual
            group["market_issued_correct"] += market_call == actual
            if net is not None:
                group["assumed_entries"] += 1
                group["entry_wins"] += model_call == actual
                group["net_dollars"] += net
        if details and (direction == "opposite" or model_call != market_call):
            changes.append(dict(ticker=row.ticker, checkpoint_ns=row.ts, model_p_yes=row.incumbent,
                                bid=row.bid, ask=row.ask, midpoint=mid, model_call=model_call,
                                market_call=market_call, outcome=actual,
                                assumed_entry_cost=float(cost) if cost is not None else None,
                                net_dollars=float(net) if net is not None else None))
    for axis in groups.values():
        for group in axis.values():
            group["net_dollars"] = float(group["net_dollars"])
    if details:
        groups["changed_markets"] = changes
    return groups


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


def run(root, artifact, *, disagreement_only=False, details=False):
    frozen = _load(_artifact_path(root,artifact))
    rows, counts = load_rows(root,frozen)
    report = dict(status="INSUFFICIENT_MATCHED_HISTORY", matched=len(rows), counts=dict(counts),
                  artifact_sha256=frozen["sha256"], exclusive_cutoff_ns=frozen["development"]["first_validation_checkpoint_ns"],
                  scenario="One contract at checkpoint ask; estimated fee reserve plus $0.01 friction. Quote age, depth and fills unverified.",
                  folds=[])
    pooled = {}
    scored = []
    for fit, cal, test in folds(rows):
        if disagreement_only:
            scored.extend(test)
            report["folds"].append(dict(start_ns=test[0].ts, end_ns=test[-1].ts,
                                        opposite=disagreements(test)["direction"]["opposite"]))
            continue
        predictions = predict(fit, cal, test)
        report["folds"].append(dict(start_ns=test[0].ts, end_ns=test[-1].ts, fit=len(fit), calibration=len(cal),
                                    metrics={k:_metrics(test,p) for k,p in predictions.items()}))
        scored.extend(test)
        for k,p in predictions.items():
            pooled.setdefault(k,[]).extend(p)
    if disagreement_only:
        if scored:
            report.update(status="HISTORICAL_DEVELOPMENT", markets=len(scored),
                          paired_audit=disagreements(scored, details=details))
        return report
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
    parser.add_argument("--disagreements", action="store_true", help="Audit the incumbent versus midpoint on the same outer folds without refitting")
    parser.add_argument("--details", action="store_true", help="Include each opposite-side or changed-gate checkpoint in the audit")
    args = parser.parse_args()
    if args.details and not args.disagreements:
        parser.error("--details requires --disagreements")
    print(json.dumps(run(args.root, args.artifact, disagreement_only=args.disagreements, details=args.details), indent=2, allow_nan=False))
