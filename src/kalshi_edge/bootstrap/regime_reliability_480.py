"""Read-only regime reliability experiment for immutable, saved live 480s BTC forecasts."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .confidence_harness_480 import _artifact_path, _eligible_finals, _load
from .config import BootstrapSettings
from .current_history import decision
from .final_history import _close_ns, _load_saved_settlement
from .market_residual_480 import Row, _paired_interval, folds, quote_scenario
from .metrics import probability_metrics
from .settlement_challenger_480 import load_settlement_shadow


@dataclass(frozen=True)
class RegimeRow(Row):
    sigma: float = 0.
    log_distance: float = 0.
    brti_age_seconds: float = 0.


FEATURES = (
    "confidence", "above", "side_aligned_market", "side_aligned_structural",
    "spread", "log_sigma", "side_aligned_log_distance", "brti_age_seconds",
    "coin_flip_risk", "risk_missing",
)


def load_rows(root, frozen):
    """Same immutable final/settlement/structural cohort as market_residual_480."""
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
        sigma = shadow.sigma_per_sqrt_second
        distance = math.log(shadow.brti_value / shadow.strike)
        age = (f.prediction_ts_ns - shadow.source_ts_ns) / 1e9
        if not (math.isfinite(sigma) and sigma > 0 and math.isfinite(distance)
                and math.isfinite(age) and 0 <= age <= 5):
            counts["invalid_regime_input"] += 1
            continue
        rows.append(RegimeRow(f.prediction_ts_ns, outcome.fetched_ts_ns, bid, ask,
                              shadow.p_yes, f.p_yes, f.coin_flip_risk_z,
                              int(outcome.result == "yes"), f.market_ticker,
                              sigma, distance, age))
    return rows, counts


def allowed(row):
    # Test the existing risk veto independently of confidence.
    return decision(.99 if row.incumbent >= .5 else .01, row.risk) != "SKIP"


def _correct(row):
    return int((row.incumbent >= .5) == bool(row.y))


def _matrix(rows):
    features = []
    for r in rows:
        above = r.incumbent >= .5
        sign = 1 if above else -1
        features.append([max(r.incumbent, 1-r.incumbent), int(above),
                         sign*((r.bid+r.ask)/2-.5), sign*(r.structural-.5),
                         r.ask-r.bid, math.log(r.sigma), sign*r.log_distance,
                         r.brti_age_seconds, 0. if r.risk is None else r.risk,
                         int(r.risk is None)])
    x = np.asarray(features, dtype=float)
    if not np.isfinite(x).all():
        raise ValueError("invalid regime features")
    return x


def directional_probabilities(rows, scores):
    # A reliability score below chance is a veto, never permission to flip.
    out = []
    for r, score in zip(rows, scores, strict=True):
        score = float(score)
        if not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError("invalid reliability probability")
        p = max(.5, score)
        out.append(p if r.incumbent >= .5 else 1-p)
    return out


def _heads(history, test):
    x, tx = _matrix(history), _matrix(test)
    y = [_correct(r) for r in history]
    if len(set(y)) < 2:
        return None
    scores = {}
    for name, width in (("confidence_only", 1), ("logistic", len(FEATURES))):
        model = make_pipeline(StandardScaler(),
                              LogisticRegression(C=.1, max_iter=1000, random_state=0))
        model.fit(x[:, :width], y)
        scores[name] = model.predict_proba(tx[:, :width])[:, 1].tolist()
    tree = GradientBoostingClassifier(n_estimators=40, learning_rate=.05,
                                      max_depth=2, min_samples_leaf=20, random_state=0)
    tree.fit(x, y)
    scores["tree"] = tree.predict_proba(tx)[:, 1].tolist()
    return scores


def _matched(rows, scores, count):
    # Count matching is a descriptive ranking comparison, not a deployable gate:
    # the block's incumbent count is known only after collecting its forecasts.
    order = sorted((i for i, r in enumerate(rows) if allowed(r)),
                   key=lambda i: (-scores[i], i))
    return set(order[:count])


def _gate(rows, selected):
    n = len(selected)
    wins = sum(_correct(rows[i]) for i in selected)
    return dict(qualified=n, correct=wins, wrong=n-wins,
                accuracy=wins/n if n else None, coverage=n/len(rows))


def _fixed(rows, probs):
    idx = {i for i, (r, p) in enumerate(zip(rows, probs, strict=True))
           if decision(p, r.risk) != "SKIP"}
    scores = probability_metrics([r.y for r in rows], probs)
    return dict(**_gate(rows, idx), brier=scores.brier, log_loss=scores.log_loss,
                quoted_scenario=quote_scenario(rows, probs))


def evaluate(rows):
    blocks, all_rows = [], []
    pooled_prob = {name: [] for name in ("incumbent", "confidence_only", "logistic", "tree")}
    pooled_matched = {name: set() for name in pooled_prob}
    paired = {name: [] for name in pooled_prob if name != "incumbent"}
    for fit, cal, test in folds(rows):
        history = [r for r in fit + cal if allowed(r)]
        if len(history) < 100:
            continue
        heads = _heads(history, test)
        if heads is None:
            continue
        raw = [r.incumbent for r in test]
        incumbent = {i for i, r in enumerate(test) if decision(r.incumbent, r.risk) != "SKIP"}
        n = len(incumbent)
        offset = len(all_rows)
        base_selected = _matched(test, [max(p, 1-p) for p in raw], n)
        block = dict(start_ns=test[0].ts, end_ns=test[-1].ts, fit_markets=len(history),
                     allowed=sum(allowed(r) for r in test), incumbent=_fixed(test, raw),
                     models={})
        pooled_prob["incumbent"].extend(raw)
        pooled_matched["incumbent"].update(offset+i for i in base_selected)
        for name, score in heads.items():
            selected = _matched(test, score, n)
            prob = directional_probabilities(test, score)
            digest = hashlib.sha256(json.dumps(score, allow_nan=False,
                                               separators=(",", ":")).encode()).hexdigest()
            block["models"][name] = dict(matched=_gate(test, selected),
                                          fixed=_fixed(test, prob), score_sha256=digest)
            pooled_prob[name].extend(prob)
            pooled_matched[name].update(offset+i for i in selected)
            paired[name].extend(_correct(r)*(int(i in selected)-int(i in base_selected))
                                for i, r in enumerate(test))
        blocks.append(block)
        all_rows.extend(test)
    report = dict(status="INSUFFICIENT_MATCHED_HISTORY", markets=len(all_rows), folds=blocks)
    if not all_rows:
        return report
    pooled = {"incumbent": _fixed(all_rows, pooled_prob["incumbent"]),
              "matched_count_incumbent": _gate(all_rows, pooled_matched["incumbent"])}
    for name in paired:
        pooled[name] = dict(matched=_gate(all_rows, pooled_matched[name]),
                            fixed=_fixed(all_rows, pooled_prob[name]),
                            paired_correct_per_market_improvement=_paired_interval(paired[name]))
    report.update(status="HISTORICAL_DEVELOPMENT", pooled=pooled, features=list(FEATURES))
    return report


def run(root, artifact):
    frozen = _load(_artifact_path(root, artifact))
    rows, counts = load_rows(root, frozen)
    return dict(artifact_sha256=frozen["sha256"], matched=len(rows), counts=dict(counts),
                exclusive_cutoff_ns=frozen["development"]["first_validation_checkpoint_ns"],
                scenario="Historical development only. Matched count is descriptive; fixed gate uses candidate probabilities and original risk veto. One hypothetical contract at checkpoint ask, estimated fees and one cent friction; quote age, depth and fills unverified.",
                **evaluate(rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=BootstrapSettings().bootstrap_dir)
    args = parser.parse_args()
    print(json.dumps(run(args.root, args.artifact), indent=2, allow_nan=False))
