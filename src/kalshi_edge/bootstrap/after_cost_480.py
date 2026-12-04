"""Walk-forward test of an after-cost margin filter for the eight-minute BTC harness."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from decimal import Decimal
import json
from pathlib import Path

from .confidence_harness_480 import _artifact_path, _load
from .config import BootstrapSettings
from .current_history import decision
from .market_residual_480 import _entry_cost, _paired_interval, folds, load_rows


ZERO = Decimal(0)
# Fixed before running the replay. Twenty neutral observations shrink sparse
# estimates toward the issued probability and introduce no directional label.
PRIOR_ENTRIES = 20


@dataclass(frozen=True)
class Entry:
    probability: Decimal
    cost: Decimal
    payout: int


def _entry(row):
    side = decision(row.incumbent, row.risk)
    cost = _entry_cost(row, row.incumbent, side)
    if cost is None:
        return None
    p = Decimal(str(row.incumbent))
    above = side == "ABOVE"
    return Entry(p if above else 1-p, cost, int(above == bool(row.y)))


def fit(rows):
    entries = [e for r in rows if (e := _entry(r)) is not None]
    # Predicted margin minus realized margin equals probability minus payout:
    # the identical all-in entry cost cancels in this paired forecast error.
    optimism = sum((e.probability - e.payout for e in entries), ZERO)
    return max(ZERO, optimism / (len(entries) + PRIOR_ENTRIES)), len(entries)


def _summarize(records):
    entries = [(e, cut) for e, cut in records if e is not None]
    n = len(entries)
    cost = sum((e.cost for e, _ in entries), ZERO)
    wins = sum(e.payout for e, _ in entries)
    expected = sum((e.probability - cut - e.cost for e, cut in entries), ZERO)
    return dict(entries=n, wins=wins, cost_dollars=float(cost), net_dollars=float(wins-cost),
                net_per_market=float((wins-cost)/len(records)),
                predicted_margin_per_entry=float(expected/n) if n else None,
                realized_margin_per_entry=float((wins-cost)/n) if n else None)


def evaluate(rows):
    blocks = []
    original_all, corrected_all = [], []
    delta = []
    for training, calibration, test in folds(rows):
        # Both earlier portions are receipt-purged by the original splitter.
        # No threshold search: freeze this one correction before the first test call.
        cut, training_entries = fit(training + calibration)
        original, corrected = [], []
        for row in test:
            entry = _entry(row)
            keep = entry is not None and entry.probability - cut > entry.cost
            original.append((entry, ZERO))
            corrected.append((entry if keep else None, cut))
            delta.append(float(entry.cost - entry.payout) if entry is not None and not keep else 0.)
        blocks.append(dict(start_ns=test[0].ts, end_ns=test[-1].ts, fit_entries=training_entries,
                           haircut=float(cut), original=_summarize(original), corrected=_summarize(corrected)))
        original_all.extend(original)
        corrected_all.extend(corrected)
    report = dict(status="INSUFFICIENT_MATCHED_HISTORY", markets=len(original_all), folds=blocks)
    if blocks:
        report.update(status="HISTORICAL_DEVELOPMENT", prior_entries=PRIOR_ENTRIES,
                      pooled=dict(original=_summarize(original_all), corrected=_summarize(corrected_all)),
                      paired_net_improvement_per_market=_paired_interval(delta),
                      positive_and_better_blocks=sum(
                          b["corrected"]["net_dollars"] > max(0., b["original"]["net_dollars"]) for b in blocks))
    return report


def run(root, artifact):
    frozen = _load(_artifact_path(root, artifact))
    rows, counts = load_rows(root, frozen)
    return dict(artifact_sha256=frozen["sha256"], matched=len(rows), counts=dict(counts),
                exclusive_cutoff_ns=frozen["development"]["first_validation_checkpoint_ns"],
                scenario="One hypothetical contract held to settlement at checkpoint ask, estimated fee reserve and one cent friction; fills and depth unverified.",
                **evaluate(rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=BootstrapSettings().bootstrap_dir)
    args = parser.parse_args()
    print(json.dumps(run(args.root, args.artifact), indent=2, allow_nan=False))
