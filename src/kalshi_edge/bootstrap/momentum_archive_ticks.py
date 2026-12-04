"""Noncommercial historical tick research; no models exported and no trading.

Use receipt-time bins [s,s+1), joined to the exclusive snapshot timestamp.
Book deltas measure net additions/removals, not a reconstructed order book,
and cannot identify cancellation versus execution. Exclude snapshot resets.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from .momentum_archive import (
    NS, DATE, REVISION, FILES, DAY_START, INCIDENT_START, INCIDENT_END,
    download, load, benchmark,
)

EVENT_FILES={
    "book":("kalshieye-data/book_l2/date=2026-10-25/series=KXBTC15M/book_l2-KXBTC15M-2026-10-25.parquet",
            "e0a8456188d03e07845ca4767b106fb4039aa0e5ea63087ee0191796e9c8d17b"),
    "trades":("kalshieye-data/trades/date=2026-10-25/series=KXBTC15M/trades-KXBTC15M-2026-10-25.parquet",
              "e6a7a5d11aae1f7d0aeb09d4c625cf5125679eb4eba7926e5b62627060d4bab0"),
}

BOOK_SQL="""
WITH raw AS (
    SELECT ticker, epoch_ns(ts_recv)//1000000000 AS sec, is_snapshot, side, price, size,
           coalesce(is_snapshot=false AND side IN ('yes','no') AND isfinite(price)
                    AND price BETWEEN 0 AND 1 AND isfinite(size),false) AS delta_ok
    FROM read_parquet(?) WHERE series='KXBTC15M'
)
SELECT ticker, sec,
       sum(CASE WHEN delta_ok AND side='yes' AND size>0 THEN size ELSE 0 END),
       sum(CASE WHEN delta_ok AND side='yes' AND size<0 THEN -size ELSE 0 END),
       sum(CASE WHEN delta_ok AND side='no' AND size>0 THEN size ELSE 0 END),
       sum(CASE WHEN delta_ok AND side='no' AND size<0 THEN -size ELSE 0 END),
       count(*) FILTER (WHERE delta_ok),
       count(*) FILTER (WHERE is_snapshot=true),
       count(*) FILTER (WHERE NOT delta_ok AND is_snapshot IS DISTINCT FROM true)
FROM raw GROUP BY ticker,sec
"""

TRADE_SQL="""
WITH raw AS (
    SELECT ticker, epoch_ns(ts_recv)//1000000000 AS sec, ts_recv,ts_venue,taker_side,size,
           coalesce(ts_recv IS NOT NULL AND ts_venue IS NOT NULL AND ts_recv>=ts_venue
                    AND taker_side IN ('yes','no') AND isfinite(size) AND size>0
                    AND isfinite(yes_price) AND yes_price BETWEEN 0 AND 1
                    AND trade_id IS NOT NULL AND trade_id<>'',false) AS valid
    FROM read_parquet(?) WHERE series='KXBTC15M'
)
SELECT ticker,sec,
       sum(CASE WHEN valid AND ts_recv>ts_venue AND taker_side='yes' THEN size ELSE 0 END),
       sum(CASE WHEN valid AND ts_recv>ts_venue AND taker_side='no' THEN size ELSE 0 END),
       count(*) FILTER (WHERE valid AND ts_recv>ts_venue AND taker_side='yes'),
       count(*) FILTER (WHERE valid AND ts_recv>ts_venue AND taker_side='no'),
       count(*) FILTER (WHERE valid AND ts_recv=ts_venue),
       count(*) FILTER (WHERE NOT valid)
FROM raw GROUP BY ticker,sec
"""


def aggregate(paths):
    import duckdb
    import pyarrow as pa
    import pyarrow.parquet as pq
    for name,required in (("book",("ts_recv",)),("trades",("ts_recv","ts_venue"))):
        schema=pq.ParquetFile(paths[name]).schema_arrow
        for field in required:
            t=schema.field(field).type
            if not pa.types.is_timestamp(t) or t.unit!="ns" or t.tz!="UTC":
                raise ValueError(f"Unexpected {name} {field} schema: {t}")
    books=defaultdict(dict)
    trades=defaultdict(dict)
    with duckdb.connect() as db:
        db.execute("SET threads=4")
        db.execute("SET memory_limit='1GB'")
        db.execute("SET TimeZone='UTC'")
        # Check duplicate trade IDs instead of silently double-counting flow.
        total,unique=db.execute("""SELECT count(*),count(DISTINCT trade_id)
            FROM read_parquet(?) WHERE series='KXBTC15M'""",[str(paths["trades"])]).fetchone()
        if total!=unique:
            raise ValueError("Duplicate or missing trade IDs; archive audit required")
        for name,sql,result in (("book",BOOK_SQL,books),("trades",TRADE_SQL,trades)):
            for ticker,sec,*values in db.execute(sql,[str(paths[name])]).fetchall():
                if not isinstance(ticker,str) or not ticker.startswith("KXBTC15M-") or type(sec) is not int:
                    raise ValueError(f"Invalid {name} timestamp or ticker")
                if not DAY_START//NS<=sec<(DAY_START//NS)+86400:
                    # Midnight boundary snapshots can belong to the next day.
                    if name=="book" and sec==(DAY_START//NS)+86400 and values[4]==0:
                        continue
                    raise ValueError(f"Unexpected {name} date")
                result[ticker][sec]=tuple(values)
    audit={"book_seconds":sum(map(len,books.values())),
           "trade_seconds":sum(map(len,trades.values())),
           "book_delta_rows":sum(r[4] for b in books.values() for r in b.values()),
           "snapshot_level_rows":sum(r[5] for b in books.values() for r in b.values()),
           "invalid_book_rows":sum(r[6] for b in books.values() for r in b.values()),
           "recorded_trades":sum(r[2]+r[3] for b in trades.values() for r in b.values()),
           "excluded_equal_timestamp_trades":sum(r[4] for b in trades.values() for r in b.values()),
           "invalid_trade_rows":sum(r[5] for b in trades.values() for r in b.values()),
           "trade_rows":total}
    return books,trades,audit


def event_features(book,trades,t,sign):
    if t%NS or sign not in (-1,1):
        return None
    sec=t//NS
    seconds=range(sec-30,sec)
    # Our snapshot benchmark already demands all observed seconds.
    # Require observed valid delta activity in each historical bin too.
    if any(s not in book or book[s][4]<=0 or book[s][5] or book[s][6] for s in seconds):
        return None
    if any(trades.get(s,(0,)*6)[5] for s in seconds):
        return None
    result={}
    for w in (1,2,5,10,15,30):
        a,b,c,d,n,_,_=[sum(book[s][i] for s in range(sec-w,sec)) for i in range(7)]
        buy,sell,buys,sells,backfills,_=[sum(trades.get(s,(0,)*6)[i] for s in range(sec-w,sec)) for i in range(6)]
        if sign==-1:
            a,b,c,d=c,d,a,b
            buy,sell=sell,buy
            buys,sells=sells,buys
        net=a+d-b-c
        gross=a+b+c+d
        result.update({f"event_bid_add_{w}":a,f"event_bid_remove_{w}":b,
                       f"event_ask_add_{w}":c,f"event_ask_remove_{w}":d,
                       f"event_delta_imbalance_{w}":net/gross if gross else 0.,
                       f"event_delta_rate_{w}":n/w,
                       f"event_liquidity_turnover_{w}":gross/w,
                       f"event_trade_net_{w}":buy-sell,
                       f"event_trade_volume_{w}":buy+sell,
                       f"event_trade_imbalance_{w}":(buy-sell)/(buy+sell) if buy+sell else 0.,
                       f"event_trade_count_{w}":buys+sells,
                       f"event_trade_count_imbalance_{w}":(buys-sells)/(buys+sells) if buys+sells else 0.})
    result["event_trade_acceleration"]=result["event_trade_net_2"]/2-(result["event_trade_net_10"]-result["event_trade_net_2"])/8
    result["event_delta_acceleration"]=result["event_delta_imbalance_2"]-result["event_delta_imbalance_10"]
    for side in ("bid","ask"):
        for action in ("add","remove"):
            key=f"event_{side}_{action}_"
            result[key+"acceleration"]=result[key+"2"]/2-(result[key+"10"]-result[key+"2"])/8
    return result


def join_examples(examples,bounds,books,trades):
    selected=[]
    features=[]
    for e in examples:
        ticker,t,base,_,_=e
        if ticker not in books or ticker not in trades:
            continue
        f=event_features(books[ticker],trades[ticker],t,base["side"])
        if f is not None:
            selected.append(e)
            features.append(f)
    tickers={e[0] for e in selected}
    return selected,features,[b for b in bounds if b[0] in tickers]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path("data/bootstrap"))
    p.add_argument("--noncommercial-research",action="store_true")
    p.add_argument("--horizon",type=int,choices=(5,10,15,30,60),default=15)
    p.add_argument("--audit-only",action="store_true")
    args=p.parse_args()
    if not args.noncommercial_research:
        p.error("CC BY-NC 4.0 noncommercial research only; explicit acknowledgement required")
    paths=download(args.root,{**FILES,**EVENT_FILES})
    examples,bounds,snapshot_audit=load(paths,horizon=args.horizon)
    books,trades,audit=aggregate(paths)
    cohort,features,matched_bounds=join_examples(examples,bounds,books,trades)
    report={"status":"AUDIT_ONLY","source":"Kalshi Eye / kalshi-order-book-sample",
            "revision":REVISION,"date":DATE,"license":"CC BY-NC 4.0","checksum_verified":True,
            "horizon_seconds":args.horizon,"sample_spacing_seconds":args.horizon+5,
            "snapshot_audit":snapshot_audit,"event_audit":audit,
            "matched_markets":len(matched_bounds),"matched_rows":len(cohort),
            "match_coverage":len(cohort)/len(examples) if examples else None,
            "added_event_features":len(features[0]) if features else 0,
            "limitations":"Raw events aggregated by recorder receipt second, not full book reconstruction. Snapshot resets and missing delta bins excluded; no independent sequence completeness guarantee. Equal receipt/venue timestamps excluded conservatively because provider uses them for recovered trades. No separation of cancellations and executions. Same-cohort historical midpoint labels, not executable returns; no live export or promotion."}
    if not args.audit_only:
        report.update(benchmark(cohort,matched_bounds,event_features=features))
    print(json.dumps(report,indent=2,allow_nan=False))


if __name__=="__main__":
    main()
