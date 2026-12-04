"""Offline, direction-preserving calibration of issued eight-minute BTC forecasts."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import time

from .config import BootstrapSettings
from .current_history import decision
from .final_forecast import COIN_FLIP_POLICY, FINAL_CHECKPOINT_SECONDS, MAX_CHECKPOINT_LATENESS_NS
from .final_history import _close_ns, _forecasts, _load_saved_settlement
from .protected_holdout import is_reserved, load_windows
from .live import LiveModelError, load_default_bundle
from .metrics import probability_metrics
from .signal_fusion_480 import EVAL_MARKETS, _verified_examples, load_active_fusion

POLICY = "btc-480-directional-temperature-v1"
MIN_FIT = 200
FORWARD_COUNT = 100


def adjust(p: float, slope: float) -> float:
    """Scale distance from even odds in log-odds space, keeping the issued side."""
    if not 0 <= p <= 1 or not .5 <= slope <= 2:
        raise ValueError("invalid probability or calibration slope")
    if slope == 1 or p == .5:
        return p
    tail = max(1e-12, min(p, 1 - p))
    smaller = 1 / (1 + math.exp(slope * (math.log1p(-tail) - math.log(tail))))
    return min(math.nextafter(.5, 0), smaller) if p < .5 else 1 - smaller


def _fit(rows, *, center=1., penalty=8.):
    from scipy.optimize import minimize_scalar

    def loss(slope):
        total = 0.
        for row in rows:
            p = adjust(row.issued_p_yes, slope)
            likelihood = p if row.actual_yes else 1 - p
            total -= math.log(max(1e-15, likelihood))
        return total + penalty * (slope - center) ** 2

    result = minimize_scalar(loss, bounds=(.5, 2.), method="bounded")
    if not result.success or not math.isfinite(result.fun):
        raise ValueError("confidence calibration failed")
    return float(result.x) if result.fun < loss(center) else center


def _calibration(rows):
    # Sparse sides borrow the pooled correction. A fixed quadratic penalty limits
    # how much each side can diverge when its historical sample is small.
    pooled = _fit(rows)
    slopes = {"pooled": pooled}
    for name, above in (("above", True), ("below", False)):
        side = [r for r in rows if (r.issued_p_yes >= .5) == above]
        slopes[name] = _fit(side, center=pooled, penalty=16.) if side else pooled
    return slopes


def _adjusted(rows, slopes):
    return [adjust(r.issued_p_yes, slopes["above" if r.issued_p_yes >= .5 else "below"])
            for r in rows]


def compare(rows, adjusted):
    labels = [row.actual_yes for row in rows]
    issued = [row.issued_p_yes for row in rows]
    risk = [row.risk_z for row in rows]
    overlap = {key: {"markets": 0, "correct": 0 if key != "neither" else None}
               for key in ("both", "incumbent_only", "harness_only", "neither")}
    report = {"overlap": overlap}
    for name, probabilities in (("incumbent", issued), ("harness", adjusted)):
        metrics = probability_metrics(labels, probabilities)
        decisions = [decision(p, z) for p, z in zip(probabilities, risk)]
        qualified = sum(side != "SKIP" for side in decisions)
        correct = sum(side == ("ABOVE" if label else "BELOW")
                      for side, label in zip(decisions, labels))
        report[name] = dict(qualified=qualified, correct=correct, wrong=qualified - correct,
                            coverage=qualified / len(rows), gate_accuracy=correct / qualified if qualified else None,
                            all_accuracy=metrics.accuracy, brier=metrics.brier, log_loss=metrics.log_loss)
    for row, p in zip(rows, adjusted):
        if (row.issued_p_yes >= .5) != (p >= .5):
            raise ValueError("confidence harness reversed the issued direction")
        base = decision(row.issued_p_yes, row.risk_z) != "SKIP"
        candidate = decision(p, row.risk_z) != "SKIP"
        group = ("both" if candidate else "incumbent_only") if base else (
            "harness_only" if candidate else "neither")
        overlap[group]["markets"] += 1
        if base or candidate:
            overlap[group]["correct"] += int((p >= .5) == row.actual_yes)
    return report


def _canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def _artifact_path(root, path):
    path = Path(path).resolve()
    if path.is_relative_to(Path(root).resolve()):
        raise ValueError("choose an artifact path outside the bootstrap data directory")
    return path


def _load(path):
    data = json.loads(path.read_bytes())
    digest = data.pop("sha256")
    if hashlib.sha256(_canonical(data)).hexdigest() != digest or data["policy"] != POLICY:
        raise ValueError("frozen harness integrity or policy mismatch")
    return {**data, "sha256": digest}


def _store(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    data["sha256"] = hashlib.sha256(_canonical(data)).hexdigest()
    descriptor, name = tempfile.mkstemp(dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(_canonical(data))
            file.flush()
            os.fsync(file.fileno())
        os.link(temporary, path)  # Atomic exclusive publication, including concurrent freezes.
    except FileExistsError:
        pass
    finally:
        temporary.unlink(missing_ok=True)
    return _load(path)


@dataclass(frozen=True)
class Observation:
    checkpoint_ts_ns: int
    fetched_ts_ns: int
    issued_p_yes: float
    risk_z: float | None
    actual_yes: int


def _eligible_finals(root, model_hash, fusion_hash):
    windows = load_windows(root)
    eligible = []
    for final in _forecasts(root):
        if (final.checkpoint_seconds != FINAL_CHECKPOINT_SECONDS or final.model_hash != model_hash
                or final.fusion_hash != fusion_hash or is_reserved(windows, _close_ns(final))
                or final.coin_flip_policy != COIN_FLIP_POLICY
                or not 0 <= final.prediction_ts_ns - final.scheduled_ts_ns <= MAX_CHECKPOINT_LATENESS_NS):
            continue
        p, q = final.p_yes, final.p_no
        if p is None or q is None or abs(p + q - 1) > 1e-9:
            continue
        side = decision(p, final.coin_flip_risk_z)
        if final.forecast != side:
            continue
        if side == "SKIP" and final.reason not in {
            "DIRECTIONAL_PROBABILITY_AT_OR_BELOW_69_PERCENT", "COIN_FLIP_RISK_HIGH",
        }:
            continue
        if side != "SKIP" and final.reason is not None:
            continue
        eligible.append(final)
    return sorted(eligible, key=lambda f: (f.prediction_ts_ns, f.market_ticker))


def _settled(root, finals, as_of_ns):
    rows = []
    for final in finals:
        outcome = _load_saved_settlement(root, final)
        if outcome is not None and _close_ns(final) < outcome.fetched_ts_ns <= as_of_ns:
            rows.append(Observation(final.prediction_ts_ns, outcome.fetched_ts_ns,
                                    final.p_yes, final.coin_flip_risk_z, int(outcome.result == "yes")))
    return rows


def freeze(root, artifact, as_of_ns):
    path = _artifact_path(root, artifact)
    model_hash = load_default_bundle(root).bundle_sha256
    fusion = load_active_fusion(root, model_hash)
    fusion_hash = fusion.sha256 if fusion else None
    if not 0 < as_of_ns <= time.time_ns():
        raise ValueError("history cutoff must be in the past")
    if not path.exists():
        rows, _ = _verified_examples(root, model_hash)
        # Reconstruct the eligible population as of the prior evaluation; later
        # receipts may describe earlier markets and cannot enter this split.
        available = [r for r in rows if r.fetched_ts_ns <= as_of_ns]
        if len(available) < EVAL_MARKETS:
            raise ValueError("need at least 100 verified fusion examples to identify the excluded historical tail")
        tail_start = available[-EVAL_MARKETS].checkpoint_ts_ns
        # Only the exclusion boundary needs the old fusion eligibility criteria.
        # A locked forecast carries all the inputs needed by this harness.
        finals = _eligible_finals(root, model_hash, fusion_hash)
        earlier = _settled(root, (f for f in finals if f.prediction_ts_ns < tail_start), tail_start - 1)
        if len(earlier) < EVAL_MARKETS + MIN_FIT:
            raise ValueError("insufficient same-predictor evidence before the excluded tail")
        validation = earlier[-EVAL_MARKETS:]
        boundary = validation[0].checkpoint_ts_ns
        fit = [r for r in earlier[:-EVAL_MARKETS] if r.fetched_ts_ns < boundary]
        if len(fit) < MIN_FIT or len({r.actual_yes for r in fit}) < 2:
            raise ValueError("insufficient earlier settled fit evidence")
        slopes = _calibration(fit)
        development = compare(validation, _adjusted(validation, slopes))
        development.update(fit_markets=len(fit), validation_markets=len(validation),
                           fusion_tail_excluded=EVAL_MARKETS, excluded_tail_start_ns=tail_start,
                           max_fit_receipt_ns=max(r.fetched_ts_ns for r in fit),
                           first_validation_checkpoint_ns=boundary,
                           last_validation_checkpoint_ns=validation[-1].checkpoint_ts_ns)
        _store(path, dict(policy=POLICY, model_hash=model_hash, fusion_hash=fusion_hash,
                          history_as_of_ns=as_of_ns, slopes=slopes, frozen_ns=time.time_ns(),
                          development=development))
    artifact = _load(path)
    if (artifact["history_as_of_ns"], artifact["model_hash"], artifact["fusion_hash"]) != (
        as_of_ns, model_hash, fusion_hash
    ):
        raise ValueError("existing artifact belongs to a different history cutoff or predictor")
    return artifact


def score(root, artifact):
    frozen = _load(_artifact_path(root, artifact))
    now = time.time_ns()
    finals = _eligible_finals(root, frozen["model_hash"], frozen["fusion_hash"])
    # Pick the first eligible checkpoints BEFORE reading outcomes. A late or
    # missing settlement cannot swap a different market into the comparison.
    batch = [f for f in finals if frozen["frozen_ns"] < f.scheduled_ts_ns
             and f.prediction_ts_ns <= now][:FORWARD_COUNT]
    rows = _settled(root, batch, now)
    report = dict(status="COLLECTING", eligible=len(batch), settled=len(rows),
                  required=FORWARD_COUNT, sha256=frozen["sha256"])
    if len(rows) == FORWARD_COUNT:
        report.update(compare(rows, _adjusted(rows, frozen["slopes"])),
                      status="FORWARD_COMPLETE", markets=len(rows),
                      first_checkpoint_ns=rows[0].checkpoint_ts_ns,
                      last_receipt_ns=max(r.fetched_ts_ns for r in rows))
    return report


def _matched_correct(rows, count):
    # Descriptive ranking benchmark: use the harness call count, never outcomes.
    # Stable sorting breaks exact confidence ties in original checkpoint order.
    allowed = [r for r in rows if decision(1., r.risk_z) != "SKIP"]
    ranked = sorted(allowed, key=lambda r: abs(r.issued_p_yes - .5), reverse=True)
    return sum((r.issued_p_yes >= .5) == r.actual_yes for r in ranked[:count])


def _walk_folds(rows):
    """Apply the same recipe in expanding, disjoint 100-market validation blocks."""
    folds, scored, predictions = [], [], []
    skipped = matched_correct = 0
    first = MIN_FIT + len(rows) % EVAL_MARKETS
    for start in range(first, len(rows), EVAL_MARKETS):
        block = rows[start:start + EVAL_MARKETS]
        boundary = block[0].checkpoint_ts_ns
        training = [r for r in rows[:start] if r.fetched_ts_ns < boundary]
        if len(training) < MIN_FIT or len({r.actual_yes for r in training}) < 2:
            skipped += 1
            continue
        slopes = _calibration(training)
        adjusted = _adjusted(block, slopes)
        result = compare(block, adjusted)
        matched = _matched_correct(block, result["harness"]["qualified"])
        matched_correct += matched
        folds.append(dict(first_checkpoint_ns=boundary, last_checkpoint_ns=block[-1].checkpoint_ts_ns,
                          markets=len(block), fit_markets=len(training), slopes=slopes,
                          incumbent=result["incumbent"], harness=result["harness"],
                          matched_count_incumbent_correct=matched))
        scored.extend(block)
        predictions.extend(adjusted)
    report = dict(status="HISTORICAL_DEVELOPMENT" if folds else "INSUFFICIENT_HISTORY",
                  earlier_markets=len(rows), skipped_blocks=skipped, markets=len(scored), folds=folds)
    if scored:
        pooled = compare(scored, predictions)
        count = pooled["harness"]["qualified"]
        report.update(pooled=pooled, matched_count_incumbent=dict(
            qualified=count, correct=matched_correct, wrong=count - matched_correct,
            accuracy=matched_correct / count if count else None))
    return report


def walkforward(root, artifact):
    frozen = _load(_artifact_path(root, artifact))
    stop = frozen["development"]["first_validation_checkpoint_ns"]
    finals = _eligible_finals(root, frozen["model_hash"], frozen["fusion_hash"])
    rows = _settled(root, (f for f in finals if f.prediction_ts_ns < stop), stop - 1)
    return dict(sha256=frozen["sha256"], exclusive_cutoff_ns=stop, **_walk_folds(rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("freeze", "score", "walkforward"))
    parser.add_argument("--root", type=Path, default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--history-as-of", help="prior evaluation time in ISO 8601 with timezone")
    args = parser.parse_args()
    try:
        if args.command == "freeze":
            if not args.history_as_of:
                parser.error("freeze requires --history-as-of")
            cutoff = datetime.fromisoformat(args.history_as_of)
            if cutoff.utcoffset() is None:
                parser.error("history cutoff requires a timezone")
            report = freeze(args.root, args.artifact, int(cutoff.timestamp() * 1e9))
        elif args.command == "walkforward":
            report = walkforward(args.root, args.artifact)
        else:
            report = score(args.root, args.artifact)
    except (OSError, ValueError, KeyError, LiveModelError) as exc:
        parser.exit(2, f"Harness unavailable: {exc}\n")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
