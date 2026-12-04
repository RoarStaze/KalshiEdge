"""Explicit, read-only development benchmark; never activates a model or trades."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
import time

import httpx

from .metrics import probability_metrics

MODEL = "d1:3b"
URL = "http://127.0.0.1:11434/v1/systemone"
MAX_MARKETS = 256
PROTOCOL = "local-d1-480-v1"
NAMES = (
    "base_logit", "brti_distance_bps", "brti_basis_bps",
    "brti_signed_risk_z", "near_strike_reversal_bps",
    "btc_return_15s_bps", "btc_return_60s_bps",
    "btc_taker_buy_imbalance_60s", "signed_aggressor_volume_btc",
    "kalshi_yes_taker_imbalance_60s",
)


def _prob(p):
    return type(p) in (int, float) and math.isfinite(p) and 0 <= p <= 1


def payload(row):
    """Only checkpoint evidence; no ticker, date, settlement or future data."""
    if len(row.vector) != len(NAMES) or not all(
            type(v) in (int, float) and math.isfinite(v) for v in row.vector):
        raise ValueError("Invalid checkpoint features")
    if not _prob(row.issued_p_yes):
        raise ValueError("Invalid issued incumbent probability")
    state = {"seconds_remaining": 480, "incumbent_p_yes": row.issued_p_yes,
             **dict(zip(NAMES, row.vector))}
    return {
        "model": MODEL, "state": state,
        "questions": {"settlement": {
            "type": "choice",
            "instructions": (
                "Using only these checkpoint signals, which final settlement "
                "outcome is more likely in eight minutes? Positive strike "
                "distance is above the threshold; positive flow is buying. "
                "Use both possible outcomes, accounting for uncertainty."
            ),
            "criteria": {
                "above": "YES: Bitcoin meets the market's above-strike settlement condition.",
                "below": "NO: Bitcoin does not meet that condition.",
            },
        }}, "keep_alive": "5m",
    }


def parse_probability(response):
    try:
        answer = response["answers"]["settlement"]
        p = answer["probabilities"]
        a, b = p["above"], p["below"]
        if (answer["type"] != "choice" or set(p) != {"above", "below"}
                or not _prob(a) or not _prob(b)
                or abs(a + b - 1) > .001):
            raise ValueError("Invalid decision probability distribution")
        return float(a) / (a + b)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid System One response") from exc


def infer(client, row):
    response = client.post(URL, json=payload(row))
    response.raise_for_status()
    return parse_probability(response.json())


def evaluate(rows, predict, *, limit):
    if type(limit) is not int or not 1 <= limit <= MAX_MARKETS:
        raise ValueError(f"limit must be 1..{MAX_MARKETS}")
    ordered = sorted(rows, key=lambda r: (r.checkpoint_ts_ns, r.ticker))
    if len({r.ticker for r in ordered}) != len(ordered):
        raise ValueError("Duplicate market in verified cohort")
    cohort = ordered[-limit:]
    result = {"protocol": PROTOCOL, "status": "NO_ELIGIBLE_DATA",
              "eligible": len(ordered), "evaluated": 0, "model": MODEL,
              "research_only": True}
    if not cohort:
        return result
    if any(not _prob(r.issued_p_yes) or r.actual_yes not in (0, 1)
           for r in cohort):
        raise ValueError("Invalid verified baseline or settlement")
    base, labels, scores, latency = [], [], [], []
    for row in cohort:
        start = time.perf_counter()
        p = predict(row)
        latency.append(time.perf_counter() - start)
        if not _prob(p):
            raise ValueError("Invalid model probability")
        scores.append(float(p))
        base.append(float(row.issued_p_yes))
        labels.append(int(row.actual_yes))
    result.update(status="DEVELOPMENT_ONLY", evaluated=len(cohort),
                  incumbent=probability_metrics(labels, base).model_dump(mode="json"),
                  d1=probability_metrics(labels, scores).model_dump(mode="json"),
                  mean_latency_seconds=sum(latency)/len(latency),
                  first_checkpoint_ns=cohort[0].checkpoint_ts_ns,
                  last_checkpoint_ns=cohort[-1].checkpoint_ts_ns)
    return result


def main():
    from .config import BootstrapSettings
    from .live import load_default_bundle
    from .signal_fusion_480 import FEATURE_NAMES, _verified_examples

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--limit", type=int, default=32, choices=range(1, MAX_MARKETS + 1),
                        metavar="1..256")
    args = parser.parse_args()
    if tuple(FEATURE_NAMES) != NAMES:
        raise ValueError("Checkpoint schema changed; benchmark requires review")
    model_hash = load_default_bundle(args.root).bundle_sha256
    if not model_hash:
        raise ValueError("No verified incumbent model hash")
    rows, readiness = _verified_examples(args.root, model_hash)
    print(f"Eligible nonreserved markets: {len(rows)}", file=sys.stderr, flush=True)
    # No environment proxy, redirect or remote/cloud endpoint.
    with httpx.Client(timeout=120.0, trust_env=False, follow_redirects=False) as client:
        count = 0

        def predict(row):
            nonlocal count
            p = infer(client, row)
            count += 1
            print(f"d1: {count}/{min(len(rows), args.limit)}", file=sys.stderr, flush=True)
            return p

        result = evaluate(rows, predict, limit=args.limit)
    result.update(incumbent_model_hash=model_hash, readiness=readiness)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
