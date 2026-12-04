"""Fit a read-only cheap-side settlement challenger using local verified history."""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import tempfile

from .cheap_reversal import inspect_cheap_side, NS
from .cheap_reversal_model import ARTIFACT_PATH, fit_candidate
from .protected_holdout import is_reserved, load_windows


def verified_samples(root: Path, *, days: int, reserved):
    # Imported here to keep inference free of history/trading dependencies.
    from .final_history import _forecasts, _close_ns, _load_saved_settlement
    from .live import LivePredictionRecord

    outcomes = {}
    for forecast in _forecasts(root):
        close = _close_ns(forecast)
        if reserved(close):
            continue
        outcome = _load_saved_settlement(root, forecast)
        if outcome is not None:
            outcomes[forecast.market_ticker] = (close, forecast.strike, outcome.actual_side)
    for path in sorted((root / "predictions").glob("*/predictions.jsonl"))[-days:]:
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    raw = json.loads(line)
                    if not isinstance(raw, dict):
                        continue
                    official = outcomes.get(raw.get("market_ticker"))
                    if official is None:
                        continue
                    candidate = inspect_cheap_side(raw, now_ns=raw.get("prediction_ts_ns"),
                                                   market_ticker=raw.get("market_ticker"))
                    if candidate["status"] != "CANDIDATE":
                        continue
                    row = LivePredictionRecord.model_validate(raw).model_dump(mode="json")
                    close, strike, actual = official
                    if not math.isfinite(row["strike"]) or abs(row["strike"]-strike) > .011:
                        continue
                    if abs(close-row["prediction_ts_ns"]-round(row["seconds_remaining"]*NS)) > NS:
                        continue
                    won = candidate["side"] == ("UP" if actual == "ABOVE" else "DOWN")
                except (ValueError, TypeError, KeyError, ArithmeticError):
                    continue
                yield row, close, won


def train(root: Path, *, days: int) -> dict:
    windows = load_windows(root)
    if not windows:
        raise ValueError("No protected holdout manifest found. Reserve the 1,000-market window before fitting.")
    reserved = lambda close: is_reserved(windows, close)
    artifact = fit_candidate(verified_samples(root, days=days, reserved=reserved), reserved=reserved)
    target = root / ARTIFACT_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent,
                                         prefix=".candidate-", delete=False) as stream:
            tmp = Path(stream.name)
            json.dump(artifact, stream, allow_nan=False, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, target)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return {"status": artifact["status"], "path": str(target),
            "market_counts": artifact["market_counts"],
            "base_model_hash": artifact["base_model_hash"],
            "development_metrics": artifact["development_metrics"],
            "live_orders_enabled": False}


def main():
    from .config import BootstrapSettings
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--days", type=int, default=14,
                        help="Number of most recent saved prediction day files (1–90)")
    args = parser.parse_args()
    if not 1 <= args.days <= 90:
        parser.error("--days must be between 1 and 90")
    try:
        result = train(args.root.resolve(), days=args.days)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"REVERSAL_TRAIN_BLOCKED: {exc}\n")
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
