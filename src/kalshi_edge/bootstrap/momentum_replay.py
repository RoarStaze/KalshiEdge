"""Offline diagnostic comparison on existing live prediction logs; no fitting or orders."""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from itertools import groupby
from pathlib import Path

from .joint_momentum import NS, mid, assess_joint_momentum
from .joint_momentum_v2 import fresh, assess_joint_momentum_v2


def forward_label(rows,i,sign,horizon=15):
    start=rows[i]
    ticker=start["market_ticker"]
    if not fresh(start,ticker):
        return None
    t=start["prediction_ts_ns"]
    prev=t
    moves=[]
    for r in rows[i+1:]:
        if not fresh(r,ticker) or r["market_stream_epoch"]!=start["market_stream_epoch"]:
            return None
        ts=r["prediction_ts_ns"]
        if not 0<ts-prev<=3*NS or ts-t>(horizon+2)*NS:
            return None
        prev=ts
        moves.append(sign*(mid(r)-mid(start)))
        if ts-t>=horizon*NS:
            return moves[-1]>=.01-1e-9,min(moves)<=-.02+1e-9
    return None


def read_rows(path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            try:
                r=json.loads(line)
                if isinstance(r,dict) and isinstance(r.get("market_ticker"),str) and type(r.get("prediction_ts_ns")) is int:
                    yield r
            except (ValueError,TypeError):
                continue


def compare(root,days=7):
    counts={k:defaultdict(int) for k in ("V1","V2")}
    eligible=0
    markets=set()
    paths=sorted(Path(root).glob("predictions/*/predictions.jsonl"))[-days:]
    for path in paths:
        for ticker,group in groupby(read_rows(path),key=lambda r:r["market_ticker"]):
            if not ticker.startswith("KXBTC15M-"):
                continue
            rows=list(group)
            left=0
            # Labels are only obtained after each causal diagnostic is computed.
            for i,row in enumerate(rows):
                t=row["prediction_ts_ns"]
                if not fresh(row,ticker) or mid(row)==.5:
                    continue
                sign=1 if mid(row)>.5 else -1
                ask=row["kalshi_yes_ask"] if sign==1 else 1-row["kalshi_yes_bid"]
                if ask<.51-1e-9:
                    continue
                while left<i and t-rows[left]["prediction_ts_ns"]>45*NS:
                    left+=1
                history=rows[left:i+1]
                results=[assess_joint_momentum(history,now_ns=t,market_ticker=ticker),
                         assess_joint_momentum_v2(history,now_ns=t,market_ticker=ticker)]
                label=forward_label(rows,i,sign)
                if label is None:
                    continue
                continuation,adverse=label
                eligible+=1;markets.add(ticker)
                for name,r in zip(counts,results):
                    c=counts[name]
                    if r.get("direction")!=("UP" if sign==1 else "DOWN"):
                        continue
                    if r["risk"]!="UNAVAILABLE":
                        c["classified"]+=1
                    if r["momentum"]=="CONFIRMED":
                        c["confirmed"]+=1
                        c["continuations"]+=int(continuation)
                        c["confirmed_adverse"]+=int(adverse)
                    if r["risk"]=="HIGH":
                        c["high_risk"]+=1
                        c["high_risk_adverse"]+=int(adverse)
    def ratio(a,b):
        return a/b if b else None
    results={}
    for name,c in counts.items():
        results[name]={**{k:c[k] for k in ("classified","confirmed","continuations","confirmed_adverse","high_risk","high_risk_adverse")},
            "confirmation_coverage":ratio(c["confirmed"],eligible),
            "continuation_precision":ratio(c["continuations"],c["confirmed"]),
            "adverse_rate_when_confirmed":ratio(c["confirmed_adverse"],c["confirmed"]),
            "adverse_rate_when_high_risk":ratio(c["high_risk_adverse"],c["high_risk"])}
    return {"files":len(paths),"unique_markets":len(markets),"eligible_labeled_ticks":eligible,
            "horizon_seconds":15,"continuation_mid_gain_dollars":.01,"adverse_mid_excursion_dollars":.02,
            "results":results,"limitations":"Overlapping observations, descriptive comparison only; midpoint labels exclude fees and fills. No promotion decision."}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path("data/bootstrap"))
    parser.add_argument("--days",type=int,default=7)
    args=parser.parse_args()
    if not 1<=args.days<=365:
        parser.error("--days must be 1..365")
    print(json.dumps(compare(args.root,args.days),indent=2,allow_nan=False))


if __name__=="__main__":
    main()
