"""Historical Kalshi hourly markets: synthetic contracts, leakage-safe replay."""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from kalshi_edge.weather.hourly import event_for
from kalshi_edge.weather.hourly_historical_backtest import (
    archive_index_cases, compare_archived_models)
from kalshi_edge.weather.hourly_historical_markets import (
    discover_settled_markets, match_historical_markets, run_market_backtest,
)
from test_hourly_historical_backtest import _fixture_points, START

UTC = timezone.utc


def contract(city="chicago", target=None, threshold=60., yes=True, **changes):
    target = target or (START + timedelta(days=8))
    event = event_for(city, target-timedelta(minutes=1))[0]
    assert event_for(city,target-timedelta(minutes=1))[1] == target
    ticker=f"{event}-T{threshold-.01:.2f}"
    market={
        "ticker":ticker,"event_ticker":event,
        "series_ticker":"KXTEMPCHIHS","market_type":"binary",
        "status":"finalized","result":"yes" if yes else "no",
        "is_provisional":False,"rules_primary":"Kalshi Chicago Metro Weather Index",
        "yes_sub_title":f"{threshold:g}° or above",
        "floor_strike":round(threshold-.01,2),
        "created_time":(target-timedelta(hours=5)).isoformat(),
        "open_time":(target-timedelta(hours=4)).isoformat(),
        "close_time":(target-timedelta(minutes=2)).isoformat(),
        "settlement_ts":(target+timedelta(minutes=10)).isoformat(),
    }
    return {**market,**changes}


def test_paginate_both_current_and_historical_using_official_cutoff_and_exact_series():
    cutoff = START+timedelta(days=6)
    old=contract(target=START+timedelta(days=5),threshold=59.)
    recent=contract(target=START+timedelta(days=8),threshold=61.)
    calls=[]
    def handle(req):
        calls.append(req)
        if req.url.path.endswith("/historical/cutoff"):
            return httpx.Response(200,json={"market_settled_ts":cutoff.isoformat()})
        if req.url.path.endswith("/historical/markets"):
            if req.url.params.get("cursor")=="next":
                return httpx.Response(200,json={"markets":[],"cursor":""})
            return httpx.Response(200,json={"markets":[old],"cursor":"next"})
        if req.url.path.endswith("/markets"):
            assert req.url.params["series_ticker"]=="KXTEMPCHIHS"
            assert req.url.params["status"]=="settled"
            return httpx.Response(200,json={"markets":[recent],"cursor":""})
        return httpx.Response(404)
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        markets, provenance=discover_settled_markets(
            client,"chicago",START,START+timedelta(days=10))
    assert len(markets)==2
    assert provenance["historical_pages"]==2
    assert provenance["live_pages"]==1
    assert len(provenance["response_sha256"])==4  # cutoff + 2 historical + live
    assert all("series_ticker" in q.url.params or
               q.url.path.endswith("/historical/cutoff") for q in calls)
    assert all(q.method=="GET" for q in calls)


def test_pagination_fails_closed_on_repeated_cursor_duplicate_conflict_or_limit():
    market=contract()
    def handle(req):
        if req.url.path.endswith("/historical/cutoff"):
            return httpx.Response(200,json={
                "market_settled_ts":(START+timedelta(days=10)).isoformat()})
        return httpx.Response(200,json={"markets":[market],"cursor":"repeat"})
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ValueError,match="CURSOR"):
            discover_settled_markets(client,"chicago",START,START+timedelta(days=10))


def test_historical_market_outcomes_match_only_exact_events_and_causal_strikes():
    points=_fixture_points(days=12)
    cases=archive_index_cases(points,START+timedelta(days=12),lead_minutes=30)
    row=next(r for r in cases if (START+timedelta(days=8)).isoformat()==r["target_utc"])
    target=datetime.fromisoformat(row["target_utc"])
    strike=round(row["observed_index_f"]-.01,2)
    good=contract(target=target,threshold=strike,yes=True)
    late=contract(target=target,threshold=strike+2,yes=True,
                  created_time=(target-timedelta(minutes=20)).isoformat())
    off_series=contract(target=target,threshold=strike+3,yes=True,
                        series_ticker="KXTEMPCHI")
    matched, audit=match_historical_markets(cases,[good,late,off_series],"chicago")
    marked=next(r for r in matched if r["target_utc"]==row["target_utc"])
    assert marked["market_threshold_f"]==pytest.approx(strike)
    assert marked["market_outcome_yes"] is True
    assert marked["market_evidence_kind"]=="RECONSTRUCTED_KALSHI_SETTLED_NOT_FROZEN"
    assert audit["scored_distinct_hours"]==1
    assert audit["outcome_conflicts"]==0


def test_future_created_or_past_closed_markets_are_never_used():
    cases=archive_index_cases(_fixture_points(days=12),
                              START+timedelta(days=12),lead_minutes=30)
    row=next(r for r in cases if r["target_utc"]==(START+timedelta(days=8)).isoformat())
    target=datetime.fromisoformat(row["target_utc"])
    yes=row["observed_index_f"]>=60.
    late=contract(target=target,threshold=60.,yes=yes,
                  created_time=(target-timedelta(minutes=15)).isoformat())
    closed=contract(target=target,threshold=61.,yes=row["observed_index_f"]>=61.,
                    close_time=(target-timedelta(minutes=45)).isoformat())
    rows,audit=match_historical_markets(cases,[late,closed],"chicago")
    assert all(r.get("market_threshold_f") is None for r in rows)
    assert audit["scored_distinct_hours"]==0


def test_wrong_market_result_is_not_training_label_or_scored_evidence():
    cases=archive_index_cases(_fixture_points(days=12),
                              START+timedelta(days=12),lead_minutes=30)
    row=next(r for r in cases if r["target_utc"]==(START+timedelta(days=8)).isoformat())
    target=datetime.fromisoformat(row["target_utc"])
    market=contract(target=target,threshold=row["observed_index_f"]-1.,yes=False)
    rows,audit=match_historical_markets(cases,[market],"chicago")
    assert audit["outcome_conflicts"]==1
    assert audit["scored_distinct_hours"]==0
    assert all(r.get("market_outcome_yes") is None for r in rows)


def test_market_scoring_uses_identical_contract_for_v13_and_v14():
    cases=archive_index_cases(_fixture_points(days=12),
                              START+timedelta(days=12),lead_minutes=30)
    markets=[]
    for case in cases:
        t=datetime.fromisoformat(case["target_utc"])
        if t<START+timedelta(days=6):
            continue
        y=case["observed_index_f"]>=60.
        markets.append(contract(target=t,threshold=60.,yes=y))
    labeled,audit=match_historical_markets(cases,markets,"chicago")
    result=compare_archived_models(labeled,challenger="v14")
    assert audit["scored_distinct_hours"]>0
    assert result["incumbent"]["market_hours"]>0
    assert result["incumbent"]["market_hours"]==result["candidate"]["market_hours"]
    assert result["incumbent"]["brier"] is not None
    assert result["candidate"]["log_loss"] is not None
    assert result["eligible_for_live_promotion"] is False


def test_model_fit_unchanged_when_market_results_are_swapped():
    cases=archive_index_cases(_fixture_points(days=12),
                              START+timedelta(days=12),lead_minutes=30)
    other=copy.deepcopy(cases)
    for row in other:
        row.update({"market_evidence_kind":"RECONSTRUCTED_KALSHI_SETTLED_NOT_FROZEN",
                    "market_threshold_f":60.,
                    "market_outcome_yes":True})
    first=compare_archived_models(cases,challenger="v14")
    second=compare_archived_models(other,challenger="v14")
    assert first["candidate"]["mae_f"]==second["candidate"]["mae_f"]
    assert first["candidate"]["crps"]==second["candidate"]["crps"]


def test_replay_reports_explicit_insufficient_market_coverage_not_invented_metrics():
    target=START+timedelta(days=8)
    actual=next(p["temp_f"] for p in _fixture_points(days=12)
                if p["event_ms"]==int(target.timestamp()*1000))
    market=contract(target=target,yes=actual>=60.)
    def handle(request):
        if request.url.path.endswith("/historical/cutoff"):
            return httpx.Response(200,json={
                "market_settled_ts":(START+timedelta(days=10)).isoformat()})
        if request.url.path.endswith("/historical/markets"):
            return httpx.Response(200,json={"markets":[market],"cursor":""})
        if request.url.path.endswith("/markets"):
            # The requested 12-day period crosses the official handoff.
            # A valid fixture must supply the live settled page too.
            return httpx.Response(200,json={"markets":[],"cursor":""})
        if request.url.path.endswith("/calibrations"):
            return httpx.Response(200,json={"city":"chicago","units":"celsius",
                "calibrations":[{"config_version":"fixture-v1",
                    "effective_at_ms":int((START-timedelta(days=1)).timestamp()*1000)}]})
        if request.url.path.endswith("/live_data/weather/chicago"):
            lo=int(request.url.params["from"])
            hi=int(request.url.params["to"])
            values=[{"t":r["event_ms"],"v":r["temp_f"],"status":"normal","contributors":5}
                    for r in _fixture_points(days=12) if lo<=r["event_ms"]<=hi]
            return httpx.Response(200,json={"city":"chicago","units":"fahrenheit",
                                             "timeseries":values})
        return httpx.Response(404)
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result=run_market_backtest(client,cities=("chicago",),
                  start=START,end=START+timedelta(days=12),leads=(30,),
                  challenger="v14")
    group=result["groups"][0]
    assert result["mode"]=="WEATHEREDGE_ARCHIVED_SETTLED_MARKET_REPLAY_V1"
    assert result["evidence_tier"]=="RETROSPECTIVE_ASSUMED_PUBLICATION_NOT_LIVE"
    assert group["matched_hours"]>0, group
    assert group["market_scored_hours"]==1, group
    assert group["eligible_for_live_promotion"] is False
    assert result["real_orders_enabled"] is False
    assert result["v17_selective_calibration"]["mode"] == (
        "WEATHEREDGE_V17_SELECTIVE_SEALED_FINAL_MARKET_BACKTEST")
    assert result["v17_selective_calibration"]["real_orders_enabled"] is False
    v18=result["v18_retrospective_ensemble"]
    assert v18["original_publication_times_verified"] is False
    assert v18["eligible_for_live_promotion"] is False
    assert v18["groups"][0]["hours"]==1
    assert v18["groups"][0]["status"]=="INSUFFICIENT_EVIDENCE"
    transfer=result["v18_cross_config_transfer"]
    assert transfer["original_publication_times_verified"] is False
    assert transfer["eligible_for_live_promotion"] is False
    assert transfer["groups"][0]["hours"]==1
    assert transfer["groups"][0]["status"]=="INSUFFICIENT_EVIDENCE"


def test_v18_archive_rows_use_only_held_out_forecasts_and_settled_contracts():
    cases=archive_index_cases(_fixture_points(days=12),
                              START+timedelta(days=12),lead_minutes=30)
    markets=[contract(target=datetime.fromisoformat(r["target_utc"]),
                      threshold=60.,yes=r["observed_index_f"]>=60.)
             for r in cases]
    labeled,_=match_historical_markets(cases,markets,"chicago")
    ensemble=[]
    result=compare_archived_models(labeled,challenger="v14",
                                  oof_ensemble_rows=ensemble)
    assert len(ensemble)==result["candidate"]["market_hours"]>0
    by_target={r["target_utc"]:r for r in labeled}
    for r in ensemble:
        original=by_target[r["target_utc"]]
        assert r["current"]==original["current_index_f"]
        assert r["actual"]==original["observed_index_f"]
        assert r["checked_at"]==max(
            datetime.fromisoformat(original["label_received_at"]),
            datetime.fromisoformat(original["market_settlement_ts"])).isoformat()
        assert r["source_config_version"]==original["source_config_version"]
        assert r["physical"] is None
    assert min(r["target_utc"] for r in ensemble)==result["folds"][0]["start_target_utc"]

