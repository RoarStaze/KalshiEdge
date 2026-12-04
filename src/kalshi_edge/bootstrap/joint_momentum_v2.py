"""V2 continuation and reversal heuristic. Display/research only."""
from __future__ import annotations

from statistics import median

from .joint_momentum import NS, assess_joint_momentum, finite, mid, valid


def fresh(row, ticker):
    if not valid(row, ticker):
        return False
    age = row["feed_quality"].get("kalshi_stale_seconds")
    return finite(age) and 0 <= age <= 3


def contiguous(samples, ticker, now_ns, window=45):
    rows = sorted(
        (r for r in samples if isinstance(r, dict) and r.get("market_ticker") == ticker),
        key=lambda r: r["prediction_ts_ns"] if type(r.get("prediction_ts_ns")) is int else -1,
    )
    out = []
    for r in reversed(rows):
        if not fresh(r, ticker):
            break
        t = r["prediction_ts_ns"]
        if not 0 <= now_ns-t <= window*NS:
            break
        if out and (r["market_stream_epoch"] != out[-1]["market_stream_epoch"]
                    or not 0 < out[-1]["prediction_ts_ns"]-t <= 3*NS):
            break
        out.append(r)
    return out[::-1]


def pressure(row, sign, key):
    if key == "flow":
        total, signed = row.get("kalshi_taker_total_volume_10s"), row.get("kalshi_taker_signed_volume_10s")
        if finite(total) and finite(signed) and total >= 1 and abs(signed) <= total:
            return sign*signed/total
    else:
        bid, ask = row.get("kalshi_yes_bid_depth"), row.get("kalshi_yes_ask_depth")
        if finite(bid) and finite(ask) and min(bid, ask) >= 0 and bid+ask > 0:
            return sign*(bid-ask)/(bid+ask)
    return None


def assess_joint_momentum_v2(samples, *, now_ns, market_ticker):
    empty = {"direction":None,"momentum":"UNAVAILABLE","risk":"UNAVAILABLE",
             "reason":"Waiting for fresh underlying book and contiguous evidence",
             "observed_ts_ns":None,"support":[],"opposition":[],
             "calibrated_probability":None,"version":"V2"}
    rows = contiguous(samples, market_ticker, now_ns)
    if not rows or now_ns-rows[-1]["prediction_ts_ns"] > 3*NS:
        return empty
    last = rows[-1]
    t = last["prediction_ts_ns"]
    def anchor(seconds):
        return next((r for r in reversed(rows[:-1]) if seconds*NS <= t-r["prediction_ts_ns"] <= (seconds+3)*NS),None)
    short = anchor(5)
    if short is None or len(rows)<4:
        return {**empty,"observed_ts_ns":t,"reason":"Collecting five seconds of fresh market evidence"}
    sign = 1 if mid(last)>.5 else -1 if mid(last)<.5 else 0
    ask = last["kalshi_yes_ask"] if sign==1 else 1-last["kalshi_yes_bid"]
    if not sign or ask<.51-1e-9:
        return {**empty,"observed_ts_ns":t,"momentum":"MONITORING",
                "reason":"No unambiguous 51-cent side"}
    direction = "UP" if sign==1 else "DOWN"
    d5 = sign*(mid(last)-mid(short))
    long = anchor(15)
    if long is None:
        return {**empty,"observed_ts_ns":t,"direction":direction,"price":ask,
                "delta_5s":d5,"delta_15s":None,"risk":"MEDIUM",
                "momentum":"CAUTION" if d5>=.005 else "MONITORING",
                "reason":"Early evidence; collecting 15-second confirmation"}
    base = assess_joint_momentum(rows,now_ns=now_ns,market_ticker=market_ticker)
    if base["risk"]=="UNAVAILABLE":
        return {**empty,"observed_ts_ns":t}
    base = {**base,"version":"V2"}
    recent = [r for r in rows if t-r["prediction_ts_ns"] <= 5*NS]
    path = [sign*mid(r) for r in rows if r["prediction_ts_ns"] >= long["prediction_ts_ns"]]
    changes = [b-a for a,b in zip(path,path[1:])]
    travel = sum(abs(x) for x in changes)
    efficiency = max(0.,(path[-1]-path[0])/travel) if travel>1e-12 else 0.
    pullback = max(sign*mid(r) for r in recent)-sign*mid(last)
    positive_steps = sum(x>1e-9 for x in changes)
    # A median over the last three samples rejects one fleeting depth update.
    def median_pressure(rs,key):
        values = [pressure(r,sign,key) for r in rs]
        return median(values) if len(values)>=3 and all(v is not None for v in values) else None
    recent_pressure = {key:median_pressure(rows[-3:],key) for key in ("flow","depth")}
    earlier = [r for r in rows if 6*NS<=t-r["prediction_ts_ns"]<=15*NS]
    earlier_pressure = {key:median_pressure(earlier,key) for key in ("flow","depth")}
    turns = [key for key in recent_pressure if recent_pressure[key] is not None
             and earlier_pressure[key] is not None and earlier_pressure[key]>=.25
             and recent_pressure[key]<=-.25]
    base.update(trend_efficiency=round(efficiency,4),pullback_dollars=round(pullback,6),
                positive_steps=positive_steps,pressure_turns=turns)
    if pullback>=.015-1e-9 or len(turns)==2:
        base.update(risk="HIGH",momentum="FADING" if pullback>=.015-1e-9 else "CONFLICT",
                    reason="Recent peak pullback" if pullback>=.015-1e-9 else "Persistent flow and depth reversal")
    elif base["momentum"]=="CONFIRMED" and (efficiency<.55 or positive_steps<3 or turns
            or recent_pressure["flow"] is None or recent_pressure["depth"] is None
            or any(v<=-.25 for v in recent_pressure.values() if v is not None)):
        base.update(risk="MEDIUM",momentum="CAUTION",reason="Unstable path or insufficient persistent pressure")
    return base
