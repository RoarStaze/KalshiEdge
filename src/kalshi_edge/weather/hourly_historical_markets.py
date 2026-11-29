"""Replay historical Kalshi hourly weather contracts against archived Index nowcasts.

This is RETROSPECTIVE simulation, not original locally frozen forecast evidence:
both contract metadata and Kalshi Index values are retrieved AFTER settlement.
A conservative 10-minute Index publication assumption cannot certify realtime
availability, model promotion, historical fills, trading EV, or profitability.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from .hourly import API, CITIES, _valid_market, listed_event_target
from .hourly_historical_backtest import (
    MAX_DAYS, LEAD_MINUTES, _ArchiveRequestPacer, _get_archive_source,
    archive_index_cases, compare_archived_models, download_archived_index,
)
from .hourly_model_comparison import _iso
from .hourly_v17 import evaluate_v17
from .hourly_ensemble_challenger import evaluate as evaluate_v18, evaluate_archive_transfer

MAX_MARKET_PAGES = 300
MAX_SOURCE_MARKETS = 100000
MIN_PUBLISHED_LAG_SECONDS = 0
EVIDENCE_TIER = "RETROSPECTIVE_ASSUMED_PUBLICATION_NOT_LIVE"
MARKET_EVIDENCE = "RECONSTRUCTED_KALSHI_SETTLED_NOT_FROZEN"
IDENTITY = "RECONSTRUCTED_V13_VS_V14_WITH_HISTORICAL_SETTLED_MARKETS"


def _utc(value: object) -> datetime:
    if isinstance(value,str):
        value=datetime.fromisoformat(value.replace("Z","+00:00"))
    if not isinstance(value,datetime) or value.utcoffset() is None:
        raise ValueError("INVALID_HISTORICAL_MARKET_TIMESTAMP")
    return value.astimezone(timezone.utc)


def _read_source(client: httpx.Client,url: str, *,
                 pacer: _ArchiveRequestPacer, params: dict | None = None
                 ) -> tuple[dict,str]:
    body=_get_archive_source(client,url,params=params,pacer=pacer)
    digest=hashlib.sha256(body).hexdigest()
    payload=json.loads(body)
    if not isinstance(payload,dict):
        raise ValueError("INVALID_KALSHI_HISTORICAL_MARKET_BODY")
    return payload,digest


def discover_settled_markets(
        client: httpx.Client,city: str,start: datetime,end: datetime, *,
        pacer: _ArchiveRequestPacer | None = None) -> tuple[list[dict],dict]:
    """Use archive cutoff to read both official settled-market stores.

    All pages must complete. A missing, conflicting, repeated or incomplete
    response is an error, not a zero-market backtest. Historical markets have
    no date filters, so cap pagination explicitly and reject truncation.
    """
    if city not in CITIES:
        raise ValueError("UNSUPPORTED_HISTORICAL_MARKET_CITY")
    start,end=_utc(start),_utc(end)
    if not start<end or end-start>timedelta(days=MAX_DAYS):
        raise ValueError("INVALID_HISTORICAL_MARKET_RANGE")
    pace=pacer if pacer is not None else _ArchiveRequestPacer()
    cutoff_payload,cutoff_sha=_read_source(
        client,f"{API}/historical/cutoff",pacer=pace)
    cutoff=_utc(cutoff_payload["market_settled_ts"])
    seen: dict[str,dict] = {}
    digests=[cutoff_sha]
    pages={"historical":0,"live":0}

    def page_all(name: str,url: str,params: dict) -> None:
        cursors=set()
        cursor=""
        for _ in range(MAX_MARKET_PAGES):
            q={**params}
            if cursor:
                q["cursor"]=cursor
            payload,digest=_read_source(client,url,pacer=pace,params=q)
            digests.append(digest)
            pages[name]+=1
            rows=payload.get("markets")
            next_cursor=payload.get("cursor")
            if (not isinstance(rows,list) or len(rows)>1000 or
                    not isinstance(next_cursor,str) or len(next_cursor)>2048):
                raise ValueError("INVALID_KALSHI_SETTLED_MARKET_PAGE")
            for row in rows:
                if not isinstance(row,dict):
                    raise ValueError("INVALID_SETTLED_MARKET")
                ticker=row.get("ticker")
                if not isinstance(ticker,str) or not re.fullmatch(
                        r"[A-Z0-9.-]{4,160}",ticker):
                    raise ValueError("INVALID_SETTLED_MARKET_TICKER")
                # The requesting series must match the actual contract.
                if row.get("series_ticker") not in (None,CITIES[city].series):
                    raise ValueError("WRONG_KALSHI_MARKET_SERIES")
                previous=seen.get(ticker)
                if previous is not None and previous!=row:
                    raise ValueError("CONFLICTING_SETTLED_MARKET_SNAPSHOT")
                seen[ticker]=row
                if len(seen)>MAX_SOURCE_MARKETS:
                    raise ValueError("TOO_MANY_HISTORICAL_MARKETS")
            if not next_cursor:
                return
            if next_cursor==cursor or next_cursor in cursors:
                raise ValueError("HISTORICAL_MARKET_CURSOR_REPEATED")
            cursors.add(next_cursor)
            cursor=next_cursor
        raise ValueError("HISTORICAL_MARKET_PAGE_LIMIT_EXCEEDED")

    if start<cutoff:
        page_all("historical",f"{API}/historical/markets",{
            # Historical endpoint documents mutually exclusive filters.
            # Series alone identifies eligible source rows; market parsing
            # still rejects combinations and wrong event/contract types.
            "series_ticker":CITIES[city].series,"limit":400})
    if end>cutoff:
        page_all("live",f"{API}/markets",{
            "series_ticker":CITIES[city].series,"status":"settled",
            "limit":400,
            "min_settled_ts":int(max(start,cutoff).timestamp()),
            "max_settled_ts":int((end+timedelta(days=7)).timestamp())})
    relevant=[]
    for row in seen.values():
        target=listed_event_target(city,row.get("event_ticker"))
        if target is not None and start<=target<end:
            relevant.append(row)
    relevant.sort(key=lambda r:(r["event_ticker"],r["ticker"]))
    return relevant,{
        "series_ticker":CITIES[city].series,
        "historical_cutoff_utc":cutoff.isoformat(),
        "historical_pages":pages["historical"],"live_pages":pages["live"],
        "response_sha256":digests,
        "source_market_rows":len(seen),"window_market_rows":len(relevant),
        "source_endpoints":[f"{API}/historical/markets",f"{API}/markets"],
    }


def _market_at_cutoff(row: dict,city: str,target: datetime,
                      asof: datetime) -> dict | None:
    event=row.get("event_ticker")
    if listed_event_target(city,event)!=target:
        return None
    parsed=_valid_market(row,city,event,settled=True)
    if parsed is None or row.get("result") not in ("yes","no"):
        return None
    try:
        creation=_utc(row["created_time"])
        opening=_utc(row["open_time"])
        closing=_utc(row["close_time"])
        settled=_utc(row["settlement_ts"])
        if not (creation<=asof and opening<=asof<closing<=target and
                target<settled):
            return None
    except (ValueError,TypeError,KeyError,OverflowError):
        return None
    return parsed


def match_historical_markets(
        cases: list[dict], markets: list[dict], city: str
        ) -> tuple[list[dict],dict]:
    """One deterministic before-the-deadline strike per target + lead.

    Never choose market based on settlement outcome or eventual error.
    Closest to the *already-known* current Index is chosen for BOTH models.
    A contradictory market outcome is not replaced by an easier strike.
    """
    if city not in CITIES:
        raise ValueError("UNSUPPORTED_HISTORICAL_MARKET_CITY")
    by_target: dict[str,list[dict]]={}
    for market in markets:
        if not isinstance(market,dict):
            raise ValueError("INVALID_KALSHI_SETTLEMENT_RECORD")
        target=listed_event_target(city,market.get("event_ticker"))
        if target is not None:
            by_target.setdefault(target.isoformat(),[]).append(market)
    seen=set()
    enriched=[]
    scored=conflicts=missing=0
    for case in cases:
        row=dict(case)
        target=_iso(row["target_utc"])
        asof=_iso(row["forecast_asof"])
        if not asof<target or target in seen:
            raise ValueError("INVALID_OR_DUPLICATE_MARKET_REPLAY_HOUR")
        seen.add(target)
        eligible=[]
        for market in by_target.get(target.isoformat(),[]):
            parsed=_market_at_cutoff(market,city,target,asof)
            if parsed is not None:
                eligible.append((abs(parsed["threshold_f"]-
                                     float(row["current_index_f"])),
                                 parsed["ticker"],parsed,market))
        if not eligible:
            missing+=1
            enriched.append(row)
            continue
        _,_,chosen,raw=min(eligible,key=lambda item:(item[0],item[1]))
        outcome=(raw["result"]=="yes")
        observed=float(row["observed_index_f"])
        if (not math.isfinite(observed) or
                outcome!=(observed>=chosen["threshold_f"])):
            conflicts+=1
            enriched.append(row)
            continue
        row.update({
            "market_threshold_f":chosen["threshold_f"],
            "market_outcome_yes":outcome,
            "market_evidence_kind":MARKET_EVIDENCE,
            "market_ticker":chosen["ticker"],
            "market_event_ticker":chosen["event_ticker"],
            "market_settlement_ts":raw["settlement_ts"],
        })
        enriched.append(row)
        scored+=1
    return enriched,{
        "index_case_hours":len(cases),
        "scored_distinct_hours":scored,
        "outcome_conflicts":conflicts,
        "no_predeadline_market":missing,
        "strike_rule":"NEAREST_TO_PREDECISION_CURRENT_INDEX_NOT_SETTLEMENT",
        "proof_of_original_market_receipt":False,
        "proof_of_original_index_publication":False,
    }


def run_market_backtest(client: httpx.Client, *,
                        cities: tuple[str,...],start: datetime,end: datetime,
                        leads: tuple[int,...]=LEAD_MINUTES,
                        challenger: str="v14",
                        cache_dir: Path | None=None,
                        request_interval_seconds: float=2.,
                        archive_ensemble_rows: dict | None=None) -> dict:
    """Historical market scoring on existing 90-day Index evidence only."""
    start,end=_utc(start),_utc(end)
    if (not cities or any(city not in CITIES for city in cities)
            or not leads or any(lead not in LEAD_MINUTES for lead in leads)
            or challenger not in ("v13","v14") or not start<end
            or end>datetime.now(timezone.utc) or
            end-start>timedelta(days=MAX_DAYS)):
        raise ValueError("INVALID_HISTORICAL_MARKET_REPLAY_SELECTION")
    pace=_ArchiveRequestPacer(request_interval_seconds)
    report={
        "mode":"WEATHEREDGE_ARCHIVED_SETTLED_MARKET_REPLAY_V1",
        "comparison_identity": (
            "RECONSTRUCTED_V13_VS_V14_WITH_SETTLED_MARKETS"
            if challenger=="v14" else
            "RECONSTRUCTED_V12_VS_V13_WITH_SETTLED_MARKETS"),
        "status":"NO_SCORED_HISTORICAL_MARKETS",
        "start_utc":start.isoformat(),"end_utc":end.isoformat(),
        "asof_utc":datetime.now(timezone.utc).isoformat(),
        "evidence_tier":EVIDENCE_TIER,
        "receipt_assumption":"EVENT_TIME_PLUS_10_MINUTES_UNVERIFIED",
        "historical_market_metadata_first_receipt_verified":False,
        "original_publication_times_verified":False,
        "market_results": "KALSHI_SETTLED_YES_NO_RECONCILED_TO_ARCHIVED_INDEX",
        "real_orders_enabled":False,
        "calibration_certified":False,
        "any_promoted":False,
        "groups":[],
    }
    v17_oof_groups = {}
    v18_groups = []
    v18_transfer_groups = []
    for city in cities:
        try:
            points,index_source=download_archived_index(
                client,city,start,end,cache_dir=cache_dir,pacer=pace)
            market_rows,market_source=discover_settled_markets(
                client,city,start,end,pacer=pace)
        except (httpx.HTTPError,ValueError,KeyError,TypeError,
                OverflowError,json.JSONDecodeError, OSError) as exc:
            for lead in leads:
                report["groups"].append({
                    "city":city,"lead_minutes":lead,
                    "status":"HISTORICAL_SOURCE_UNAVAILABLE",
                    "reason":f"{type(exc).__name__}: {exc}"[:200],
                    "matched_hours":0,"market_scored_hours":0,
                    "eligible_for_live_promotion":False})
            continue
        for lead in leads:
            try:
                cases=archive_index_cases(points,end,lead_minutes=lead)
                matched,audit=match_historical_markets(cases,market_rows,city)
                oof_market_rows=[]
                oof_ensemble_rows=[]
                result=compare_archived_models(
                    matched,challenger=challenger,
                    oof_market_rows=oof_market_rows,
                    oof_ensemble_rows=oof_ensemble_rows)
                if archive_ensemble_rows is not None:
                    archive_ensemble_rows[(city,lead)]=[dict(row) for row in oof_ensemble_rows]
                v18_transfer_groups.append(dict(city=city, lead_minutes=lead,
                    incumbent_model='RECONSTRUCTED_'+challenger.upper(),
                    **evaluate_archive_transfer(oof_ensemble_rows)))
                by_config = {}
                for row in oof_ensemble_rows:
                    by_config.setdefault(row['source_config_version'], []).append(row)
                for cfg, rows in sorted(by_config.items()):
                    v18_groups.append(dict(city=city, lead_minutes=lead,
                        config_version=cfg, incumbent_model='RECONSTRUCTED_'+challenger.upper(),
                        **evaluate_v18(rows)))
                v17_oof_groups[(city,lead)]=[
                    {**row,"city":city,"lead_minutes":lead}
                    for row in oof_market_rows
                ]
                result.update({
                    "city":city,"lead_minutes":lead,
                    "market_scored_hours":result["candidate"]["market_hours"],
                    "market_match_audit":audit,
                    "source_index":index_source,
                    "source_markets":market_source,
                    "eligible_for_live_promotion":False,
                })
                report["groups"].append(result)
            except (ValueError,KeyError,TypeError,OverflowError,
                    ZeroDivisionError) as exc:
                report["groups"].append({
                    "city":city,"lead_minutes":lead,
                    "status":"HISTORICAL_MARKET_REPLAY_INVALID",
                    "reason":f"{type(exc).__name__}: {exc}"[:200],
                    "matched_hours":0,"market_scored_hours":0,
                    "eligible_for_live_promotion":False})
    report["v17_selective_calibration"]=evaluate_v17(v17_oof_groups)
    report["v18_retrospective_ensemble"]={
        "status": "RESEARCH_SCORED" if any(
            g["status"]=="RESEARCH_SCORED" for g in v18_groups) else "INSUFFICIENT_EVIDENCE",
        "evidence_tier": EVIDENCE_TIER,
        "original_publication_times_verified": False,
        "eligible_for_live_promotion": False,
        "real_orders_enabled": False,
        "groups": v18_groups,
    }
    report["v18_cross_config_transfer"]={
        "status": "RESEARCH_SCORED" if any(
            g["status"]=="RESEARCH_SCORED" for g in v18_transfer_groups) else "INSUFFICIENT_EVIDENCE",
        "evidence_tier": EVIDENCE_TIER,
        "original_publication_times_verified": False,
        "eligible_for_live_promotion": False,
        "real_orders_enabled": False,
        "groups": v18_transfer_groups,
    }
    report["scored_groups"]=sum(
        g["status"]=="HISTORICAL_RECONSTRUCTION_SCORED"
        for g in report["groups"])
    report["market_scored_groups"]=sum(
        g.get("market_scored_hours",0)>0 for g in report["groups"])
    report["status"]=(
        "HISTORICAL_MARKETS_SCORED" if report["market_scored_groups"] else
        "INDEX_ONLY_NO_MATCHED_SETTLEMENTS" if report["scored_groups"] else
        "HISTORICAL_SOURCE_UNAVAILABLE")
    return report


def main() -> int:
    parser=argparse.ArgumentParser(description=(
        "Score archived already-settled Kalshi weather markets against V13/V14."))
    parser.add_argument("--days",type=int,default=90)
    parser.add_argument("--end-utc",default=None)
    parser.add_argument("--city",action="append",choices=tuple(CITIES))
    parser.add_argument("--lead",type=int,action="append",choices=LEAD_MINUTES)
    parser.add_argument("--challenger",choices=("v13","v14"),default="v14")
    parser.add_argument("--cache-dir",type=Path,
                        default=Path("data/weather/historical_archive_cache_v14"))
    parser.add_argument("--request-interval-seconds",type=float,default=2.)
    parser.add_argument("--output",type=Path,
                        default=Path("data/weather/historical-settled-markets-v16.json"))
    args=parser.parse_args()
    if not 1<=args.days<=MAX_DAYS:
        parser.error("--days must be 1..90")
    end=(_utc(args.end_utc) if args.end_utc else
         datetime.now(timezone.utc).replace(
             hour=0,minute=0,second=0,microsecond=0))
    start=end-timedelta(days=args.days)
    with httpx.Client(timeout=40,follow_redirects=False,
                      headers={"User-Agent":"KalshiEdge-Weather-Historical-Market-Research/1.0"}) as client:
        report=run_market_backtest(
            client,cities=tuple(dict.fromkeys(args.city)) if args.city else tuple(CITIES),
            start=start,end=end,
            leads=tuple(dict.fromkeys(args.lead)) if args.lead else LEAD_MINUTES,
            challenger=args.challenger,cache_dir=args.cache_dir,
            request_interval_seconds=args.request_interval_seconds)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,sort_keys=True,
                                      indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("WeatherEdge historical markets | "+report["status"])
    print("City          Lead  Index cases  Settled pairs  V13/old Brier  New Brier  New MAE")
    for group in report["groups"]:
        old=group.get("incumbent") or {}
        new=group.get("candidate") or {}
        fmt=lambda x: f"{x:.4f}" if type(x) in (int,float) else "N/A"
        print(f'{group["city"]:<13} {group["lead_minutes"]:>3}m'
              f' {group.get("matched_hours",0):>11}'
              f' {group.get("market_scored_hours",0):>14}'
              f' {fmt(old.get("brier")):>13}'
              f' {fmt(new.get("brier")):>10}'
              f' {fmt(new.get("mae_f")):>8}')
    v17=report["v17_selective_calibration"]
    print("WeatherEdge V17 | "+v17["status"]+
          " | final research passes: "+str(v17["research_pass_groups"]))
    print("City          Lead  Selected  Final  Raw Brier  Cal Brier  Brier gain  Verdict")
    for group in v17["groups"]:
        metrics=group["final_test"]
        raw=metrics["raw"]
        candidate=metrics["candidate"]
        fmt=lambda x: f"{x:.4f}" if type(x) in (int,float) else "N/A"
        print(f'{group["city"]:<13} {group["lead_minutes"]:>3}m'
              f' {group["selection"]:<8}'
              f' {metrics["hours"]:>5}'
              f' {fmt(raw["brier"]):>10}'
              f' {fmt(candidate["brier"]):>10}'
              f' {fmt(metrics["brier_gain"]):>11}'
              f'  {group["research_verdict"]}')
    v18=report["v18_retrospective_ensemble"]
    print("WeatherEdge V18 retrospective | "+v18["status"])
    print("City          Lead  Final  Old Brier  New Brier  Old Acc  New Acc  Verdict")
    for group in v18["groups"]:
        old=group.get("incumbent",{})
        new=group.get("candidate",{})
        fmt=lambda x: f"{x:.4f}" if type(x) in (int,float) else "N/A"
        print(f'{group["city"]:<13} {group["lead_minutes"]:>3}m'
              f' {new.get("hours",0):>5}'
              f' {fmt(old.get("brier")):>10} {fmt(new.get("brier")):>10}'
              f' {fmt(old.get("accuracy")):>8} {fmt(new.get("accuracy")):>8}'
              f'  {group.get("verdict",group["status"])}')
    transfer=report["v18_cross_config_transfer"]
    print("WeatherEdge V18 cross-configuration research | "+transfer["status"])
    print("City          Lead  Pairs  Final  Old Brier  New Brier  Old Acc  New Acc  Verdict")
    for group in transfer["groups"]:
        old=group.get("incumbent",{})
        new=group.get("candidate",{})
        fmt=lambda x: f"{x:.4f}" if type(x) in (int,float) else "N/A"
        print(f'{group["city"]:<13} {group["lead_minutes"]:>3}m'
              f' {group["hours"]:>5} {new.get("hours",0):>5}'
              f' {fmt(old.get("brier")):>10} {fmt(new.get("brier")):>10}'
              f' {fmt(old.get("accuracy")):>8} {fmt(new.get("accuracy")):>8}'
              f'  {group.get("verdict",group["status"])}')
    print("Retrospective, 10-minute assumed Index delay; no live certification or orders.")
    print("Source-audit JSON: "+str(args.output))
    return 0 if report["market_scored_groups"] else 2


if __name__=="__main__":
    raise SystemExit(main())
