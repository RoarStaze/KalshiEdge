"""Shared causal contract continuation / reversal diagnostic, not a calibrated forecast."""
from __future__ import annotations

import math

NS = 10**9


def finite(v):
    return type(v) in (int, float) and math.isfinite(v)


def valid(r, ticker):
    if not isinstance(r, dict) or r.get("market_ticker") != ticker:
        return False
    bid, ask = r.get("kalshi_yes_bid"), r.get("kalshi_yes_ask")
    return (r.get("status") == "OK" and (r.get("feed_quality") or {}).get("healthy") is True
            and type(r.get("prediction_ts_ns")) is int and type(r.get("market_stream_epoch")) is int
            and finite(bid) and finite(ask) and 0 < bid <= ask < 1)


def mid(r):
    return (r["kalshi_yes_bid"] + r["kalshi_yes_ask"]) / 2


def reference(r):
    v, ts = r.get("brti_value"), r.get("brti_source_ts_ns")
    if finite(v) and v > 0 and type(ts) is int and 0 <= r["prediction_ts_ns"]-ts <= 3*NS:
        return v
    return None


def assess_joint_momentum(samples, *, now_ns, market_ticker):
    result = {"direction":None,"momentum":"UNAVAILABLE","risk":"UNAVAILABLE",
              "reason":"Waiting for contiguous healthy market evidence",
              "observed_ts_ns":None,"support":[],"opposition":[],"calibrated_probability":None}
    matching = [r for r in samples if isinstance(r,dict) and r.get("market_ticker")==market_ticker]
    if not matching:
        return result
    matching.sort(key=lambda r:r["prediction_ts_ns"] if type(r.get("prediction_ts_ns")) is int else -1)
    last=matching[-1]
    if not valid(last,market_ticker):
        return result
    t=last["prediction_ts_ns"]
    if not 0 <= now_ns-t <= 3*NS:
        return result
    series=[]
    previous=None
    for r in reversed(matching):
        if not valid(r,market_ticker) or r["market_stream_epoch"]!=last["market_stream_epoch"]:
            break
        ts=r["prediction_ts_ns"]
        if ts>t or t-ts>33*NS or (previous is not None and not 0<previous-ts<=3*NS):
            break
        series.append(r)
        previous=ts
    series.reverse()
    def anchor(seconds):
        return next((r for r in reversed(series[:-1]) if seconds*NS<=t-r["prediction_ts_ns"]<=(seconds+3)*NS),None)
    short,long,extra=anchor(5),anchor(15),anchor(30)
    if short is None or long is None or len(series)<8:
        return result
    result["observed_ts_ns"]=t
    m=mid(last)
    spread=last["kalshi_yes_ask"]-last["kalshi_yes_bid"]
    # Two complementary asks can both exceed 51c solely because of the spread.
    # Select the leader by midpoint and require its actual ask to meet 51c.
    sign=1 if m>.5 else -1 if m<.5 else 0
    ask=last["kalshi_yes_ask"] if sign==1 else 1-last["kalshi_yes_bid"]
    if not sign or ask<.51-1e-9:
        return {**result,"momentum":"MONITORING","reason":"No unambiguous 51-cent side"}
    direction="UP" if sign==1 else "DOWN"
    def bid(r):
        return r["kalshi_yes_bid"] if sign==1 else 1-r["kalshi_yes_ask"]
    def change(r):
        return sign*(m-mid(r))
    d5,d15=change(short),change(long)
    d30=change(extra) if extra is not None else None
    bid15=bid(last)-bid(long)
    ask15=ask-(long["kalshi_yes_ask"] if sign==1 else 1-long["kalshi_yes_bid"])
    support=[]; opposition=[]
    def vote(name,value,threshold):
        if value is None:
            return
        if value>=threshold-1e-10:
            support.append(name)
        elif value<=-threshold+1e-10:
            opposition.append(name)
    p,p0=last.get("p_yes"),long.get("p_yes")
    vote("model trend",sign*(p-p0) if finite(p) and finite(p0) else None,.01)
    b,b0=reference(last),reference(long)
    strike=last.get("strike")
    vote("BRTI",sign*(b-b0)/strike*10000 if b is not None and b0 is not None and finite(strike) and strike>0 else None,.5)
    q1,q2=last.get("kalshi_yes_bid_depth"),last.get("kalshi_yes_ask_depth")
    vote("book depth",sign*(q1-q2)/(q1+q2) if finite(q1) and finite(q2) and min(q1,q2)>=0 and q1+q2>0 else None,.25)
    total,flow=last.get("kalshi_taker_total_volume_10s"),last.get("kalshi_taker_signed_volume_10s")
    vote("trade flow",sign*flow/total if finite(total) and finite(flow) and total>=1 and abs(flow)<=total else None,.25)
    # Quote momentum needs agreement of midpoint and executable bid, not only ask.
    rising=d5>=.004999 and d15>=.009999 and bid15>=.009999 and ask15>=.009999
    adverse=d5<=-.009999 or d15<=-.019999
    wide=spread>=.04-1e-9 or spread-(long["kalshi_yes_ask"]-long["kalshi_yes_bid"])>=.02-1e-9
    if wide or adverse or len(opposition)>=2:
        risk="HIGH"
    elif rising and len(support)>=2 and ("BRTI" in support or "trade flow" in support) and not opposition and (d30 is None or d30>=0):
        risk="LOW"
    else:
        risk="MEDIUM"
    momentum=("CONFIRMED" if risk=="LOW" else "CONFLICT" if rising and risk=="HIGH"
              else "CAUTION" if rising else "FADING" if adverse else "MONITORING")
    return {**result,"direction":direction,"momentum":momentum,"risk":risk,
            "price":round(ask,6),"delta_5s":round(d5,6),"delta_15s":round(d15,6),
            "delta_30s":None if d30 is None else round(d30,6),"spread":round(spread,6),
            "support":support,"opposition":opposition,
            "reason":"Wide or widening spread" if wide else "Adverse quote movement" if adverse
                      else "Conflicting evidence" if opposition else "Aligned evidence" if risk=="LOW"
                      else "Waiting for corroboration"}
