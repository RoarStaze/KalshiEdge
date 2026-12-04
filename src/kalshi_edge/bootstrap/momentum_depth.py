"""Causal full-depth replay of MomentumRecorder's public WebSocket captures.

Book prices are in YES coordinates (including NO-side asks). Only completed,
sequence-consistent segments contribute features. No trading or live state.
"""
from __future__ import annotations

import json
import math
from bisect import bisect_left
from collections import defaultdict, deque
from decimal import Decimal, InvalidOperation
from pathlib import Path

NS = 10**9
WINDOWS = (2, 5, 10, 30)
ZERO = Decimal(0)


def number(v):
    if isinstance(v,bool):
        raise ValueError("Boolean numeric field")
    d=Decimal(str(v))
    if not d.is_finite() or abs(d)>Decimal("1e15"):
        raise ValueError("Invalid decimal")
    return d


def levels(rows):
    if not isinstance(rows,list):
        raise ValueError("Missing snapshot ladder")
    result={}
    for p,q in rows:
        p,q=number(p),number(q)
        if not ZERO<=p<=1 or q<=0 or p in result:
            raise ValueError("Invalid snapshot level")
        result[p]=q
    return result


def imbalance(a,b):
    return (a-b)/(a+b) if a+b>0 else 0.


class Book:
    def __init__(self):
        self.ladders=None
        self.sid=None
        self.seq=None
        self.best=[None,None]
        self.snapshot_ts=None
        self.quote_ts=None
        self.events=deque()
        self.trade_ids=set()

    def apply(self,kind,payload,t,ticker):
        if kind=="brti":
            return
        if kind not in ("orderbook_snapshot","orderbook_delta","trade"):
            raise ValueError("Unknown capture kind")
        msg=payload["msg"]
        if msg["market_ticker"]!=ticker:
            raise ValueError("Ticker mismatch")
        if kind=="trade":
            q=number(msg["count_fp"])
            side=msg.get("taker_outcome_side") or msg.get("taker_side")
            if q<0 or side not in ("yes","no"):
                raise ValueError("Invalid trade")
            trade_id=msg.get("trade_id")
            if trade_id is not None:
                if not isinstance(trade_id,str):
                    raise ValueError("Invalid trade ID")
                if trade_id in self.trade_ids:
                    return
                self.trade_ids.add(trade_id)
            if self.ladders is not None:
                self.events.append((t,0 if side=="yes" else 1,"trade",float(q),False))
            self.trim(t)
            return
        sid,seq=payload["sid"],payload["seq"]
        if type(sid) is not int or type(seq) is not int or min(sid,seq)<0:
            raise ValueError("Invalid sequence")
        if kind=="orderbook_snapshot":
            if self.sid==sid and self.seq is not None and seq<=self.seq:
                raise ValueError("Out-of-order snapshot")
            self.ladders=[levels(msg["yes_dollars_fp"]),levels(msg["no_dollars_fp"])]
            self.best=[max(self.ladders[0],default=None),min(self.ladders[1],default=None)]
            self.snapshot_ts=t
            self.events.clear()
        else:
            if self.ladders is None or sid!=self.sid or seq!=self.seq+1:
                raise ValueError("Delta without contiguous snapshot")
            side=msg["side"]
            if side not in ("yes","no"):
                raise ValueError("Invalid book side")
            i=0 if side=="yes" else 1
            p,d=number(msg["price_dollars"]),number(msg["delta_fp"])
            if not ZERO<=p<=1:
                raise ValueError("Invalid price")
            ladder=self.ladders[i]
            q=ladder.get(p,ZERO)+d
            if q<0:
                raise ValueError("Negative queue")
            best=self.best[i]
            # Within 3c of the pre-update best, including improving levels.
            near=best is None or (best-p if i==0 else p-best)<=Decimal(".03")
            if q:
                ladder[p]=q
                if best is None or (p>best if i==0 else p<best):
                    self.best[i]=p
            else:
                ladder.pop(p,None)
                if p==best:
                    self.best[i]=(max if i==0 else min)(ladder,default=None)
            if d:
                self.events.append((t,i,"add" if d>0 else "remove",float(abs(d)),near))
        self.sid,self.seq=sid,seq
        self.quote_ts=t
        self.trim(t)

    def trim(self,t):
        while self.events and self.events[0][0]<t-30*NS:
            self.events.popleft()

    def features(self,t,f):
        if self.ladders is None or self.quote_ts is None or self.snapshot_ts is None:
            return None
        if not 0<=t-self.quote_ts<=3*NS or t-self.snapshot_ts<30*NS:
            return None
        b,a=self.best
        if b is None or a is None or not ZERO<b<=a<1:
            return None
        sign=f["side"]
        if sign not in (-1,1):
            return None
        midpoint=float((a+b)/2)
        spread=float(a-b)
        if abs(.5+sign*(midpoint-.5)-f["mid"])>1e-6 or abs(spread-f["spread"])>1e-6:
            return None
        age=f.get("quote_age")
        if type(age) not in (float,int) or not math.isfinite(age) or abs((t-self.quote_ts)/NS-age)>.25:
            return None
        bid,ask=self.ladders
        # Normalize DOWN by swapping the two queues and reflecting prices.
        if sign==-1:
            bid,ask=ask,bid
            bid={1-p:q for p,q in bid.items()}
            ask={1-p:q for p,q in ask.items()}
        bids=sorted(bid.items(),reverse=True)
        asks=sorted(ask.items())
        bp,bq=bids[0]; ap,aq=asks[0]
        micro=(ap*bq+bp*aq)/(bq+aq)
        out={"depth_microprice_edge":float(micro-(bp+ap)/2),
             "depth_best_imbalance":imbalance(float(bq),float(aq)),
             "depth_total_imbalance":imbalance(float(sum(bid.values())),float(sum(ask.values()))),
             "depth_bid_levels":len(bids),"depth_ask_levels":len(asks)}
        for n in (3,5,10):
            x,y=float(sum(q for _,q in bids[:n])),float(sum(q for _,q in asks[:n]))
            out.update({f"depth_bid_top{n}":x,f"depth_ask_top{n}":y,f"depth_imbalance_top{n}":imbalance(x,y)})
        for cents in (1,3,5):
            band=Decimal(cents)/100
            x=float(sum(q for p,q in bids if bp-p<=band))
            y=float(sum(q for p,q in asks if p-ap<=band))
            out.update({f"depth_bid_band{cents}":x,f"depth_ask_band{cents}":y,
                        f"depth_imbalance_band{cents}":imbalance(x,y)})
        weighted_bid=sum(float(q)/(1+100*float(bp-p)) for p,q in bids)
        weighted_ask=sum(float(q)/(1+100*float(p-ap)) for p,q in asks)
        out["depth_weighted_imbalance"]=imbalance(weighted_bid,weighted_ask)
        self.trim(t)
        totals={w:defaultdict(float) for w in WINDOWS}
        for ts,side,kind,q,near in self.events:
            if ts>=t:
                continue
            side=side if sign==1 else 1-side
            for w in WINDOWS:
                if ts<t-w*NS:
                    continue
                d=totals[w]
                d[(side,kind)]+=q
                if near and kind!="trade":
                    d[(side,"near_"+kind)]+=q
        for w,d in totals.items():
            for i,side in enumerate(("bid","ask")):
                for kind in ("add","remove","near_add","near_remove"):
                    out[f"depth_{side}_{kind}_{w}"]=d[i,kind]
            buy,sell=d[0,"trade"],d[1,"trade"]
            net=d[0,"add"]+d[1,"remove"]-d[1,"add"]-d[0,"remove"]
            gross=sum(d[i,k] for i in (0,1) for k in ("add","remove"))
            near_net=d[0,"near_add"]+d[1,"near_remove"]-d[1,"near_add"]-d[0,"near_remove"]
            near_gross=sum(d[i,k] for i in (0,1) for k in ("near_add","near_remove"))
            out.update({f"depth_ofi_{w}":net/max(gross,1),f"depth_near_ofi_{w}":near_net/max(near_gross,1),
                        f"depth_trade_net_{w}":buy-sell,f"depth_trade_volume_{w}":buy+sell,
                        f"depth_trade_imbalance_{w}":imbalance(buy,sell)})
        out["depth_trade_acceleration"]=out["depth_trade_net_2"]/2-(out["depth_trade_net_10"]-out["depth_trade_net_2"])/8
        out["depth_ofi_acceleration"]=out["depth_ofi_2"]-out["depth_ofi_10"]
        return out


def scan_captures(root,examples):
    """Join only prior received events, exact current quote and complete segments."""
    targets=defaultdict(list)
    for i,e in enumerate(examples):
        targets[e[0]].append((e[1],i))
    for group in targets.values():
        group.sort()
    matched={}
    ambiguous=set()
    paths=sorted((Path(root)/"momentum"/"kalshi").glob("*.jsonl"))
    audit=dict(capture_files=len(paths),capture_rows=0,complete_segments=0,
               invalid_segments=0,incomplete_segments=0,no_target_segments=0,
               quote_or_history_rejections=0,ambiguous_rows=0,matched_rows=0,matched_markets=0)
    for path in paths:
        state=None
        def finish(complete):
            if state is None:
                return
            if state["bad"]:
                audit["invalid_segments"]+=1
            elif not complete:
                audit["incomplete_segments"]+=1
            elif not state["targets"]:
                audit["no_target_segments"]+=1
            else:
                audit["complete_segments"]+=1
                for i,f in state["pending"].items():
                    if i in matched or i in ambiguous:
                        ambiguous.add(i)
                        matched.pop(i,None)
                    else:
                        matched[i]=f
        def drain(t):
            candidates=state["targets"]
            while state["at"]<len(candidates) and candidates[state["at"]][0]<=t:
                ts,i=candidates[state["at"]]
                state["at"]+=1
                # End timestamp itself is not an active observation.
                if ts>=state["close"]:
                    continue
                f=state["book"].features(ts,examples[i][2])
                if f is None:
                    audit["quote_or_history_rejections"]+=1
                else:
                    state["pending"][i]=f
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                audit["capture_rows"]+=1
                try:
                    r=json.loads(line)
                    if not isinstance(r,dict):
                        raise ValueError("Invalid row")
                    kind=r["kind"]
                    t=r["receive_ts_ns"]
                    if type(t) is not int or t<=0 or r["schema"]!=1 or r["venue"]!="kalshi":
                        raise ValueError("Invalid capture schema")
                    ticker,segment=r["ticker"],r["segment"]
                    if not isinstance(ticker,str) or not isinstance(segment,str) or not segment:
                        raise ValueError("Invalid identity")
                    if kind=="start":
                        finish(False)
                        state=None
                        p=r["payload"]
                        close=p["close_ts_ns"]
                        if (r["ordinal"]!=0 or p["book_price_convention"]!="yes"
                            or type(close) is not int or close<=t):
                            raise ValueError("Invalid start")
                        group=targets.get(ticker,[])
                        lo=bisect_left(group,(t,-1))
                        hi=bisect_left(group,(close,-1))
                        state=dict(ticker=ticker,segment=segment,close=close,ordinal=0,last=t,
                                   bad=False,book=Book(),targets=group[lo:hi],at=0,pending={})
                        continue
                    if state is None:
                        continue
                    if state["bad"]:
                        if kind=="end":
                            finish(False);state=None
                        continue
                    if (ticker!=state["ticker"] or segment!=state["segment"]
                        or type(r["ordinal"]) is not int or r["ordinal"]!=state["ordinal"]+1
                        or t<state["last"]):
                        raise ValueError("Broken segment provenance")
                    state["ordinal"]=r["ordinal"]
                    state["last"]=t
                    if state["targets"]:
                        # Query BEFORE applying this event, even at equal timestamps.
                        drain(t-1 if kind=="end" else t)
                        if kind!="end":
                            state["book"].apply(kind,r["payload"],t,ticker)
                    if kind=="end":
                        finish(True)
                        state=None
                except (ValueError,KeyError,TypeError,ArithmeticError,InvalidOperation,IndexError):
                    if state is not None:
                        state["bad"]=True
        finish(False)
    audit["ambiguous_rows"]=len(ambiguous)
    audit["matched_rows"]=len(matched)
    audit["matched_markets"]=len({examples[i][0] for i in matched})
    return matched,audit
