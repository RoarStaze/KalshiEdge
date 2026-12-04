"""Read-only cheap-side settlement research. Not a fitted reversal probability."""
from __future__ import annotations

import math
from typing import Any

NS = 10**9
MAX_PRICE = .20
MAX_AGE_NS = 5 * NS


def _number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def inspect_cheap_side(row: dict, *, now_ns: int, market_ticker: str) -> dict:
    result = dict(status="UNAVAILABLE", side=None, quoted_ask=None, quote_depth=None,
                  standard_p_yes=None, standard_probability=None, gross_edge=None,
                  reversal_probability=None, live_orders_enabled=False,
                  model_status="NOT_TRAINED", observed_ts_ns=None)
    if not isinstance(row, dict) or not isinstance(market_ticker, str) or not market_ticker.startswith("KXBTC15M-"):
        return result
    ts = row.get("prediction_ts_ns")
    p, q = row.get("p_yes"), row.get("p_no")
    remaining = row.get("seconds_remaining")
    health = row.get("feed_quality")
    if (row.get("market_ticker") != market_ticker or type(ts) is not int
            or type(now_ns) is not int or not 0 <= now_ns-ts <= MAX_AGE_NS
            or row.get("status") != "OK" or not isinstance(health, dict)
            or health.get("healthy") is not True or not _number(remaining)
            or not (now_ns-ts)/NS < remaining <= 900
            or not all(_number(v) and 0 <= v <= 1 for v in (p, q))
            or abs(p+q-1) > 1e-6):
        return result
    result.update(standard_p_yes=p, observed_ts_ns=ts)
    bid, ask = row.get("kalshi_yes_bid"), row.get("kalshi_yes_ask")
    if not (all(_number(v) for v in (bid, ask)) and 0 <= bid <= ask <= 1):
        result["status"] = "NO_QUOTE"
        return result
    candidates = [("UP", round(ask, 8), p, row.get("kalshi_yes_ask_depth")),
                  ("DOWN", round(1-bid, 8), q, row.get("kalshi_yes_bid_depth"))]
    cheap = [c for c in candidates if 0 < c[1] <= MAX_PRICE]
    if not cheap:
        result["status"] = "NO_CHEAP_SIDE"
        return result
    side, price, probability, depth = min(cheap, key=lambda c: c[1])
    result.update(status="CANDIDATE", side=side, quoted_ask=price,
                  quote_depth=depth if _number(depth) and depth >= 0 else None,
                  standard_probability=probability, gross_edge=round(probability-price, 8))
    return result
