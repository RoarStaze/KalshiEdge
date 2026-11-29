"""V17 must select calibrators on earlier dates and score a sealed final period."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone

from kalshi_edge.weather.hourly_v17 import evaluate_v17
from kalshi_edge.weather.hourly_historical_backtest import (
    archive_index_cases, compare_archived_models)
from kalshi_edge.weather.hourly_historical_markets import match_historical_markets
from test_hourly_historical_backtest import _fixture_points, START
from test_hourly_historical_markets import contract

UTC = timezone.utc


def observations(city="chicago", lead=30, *, days=24, hours=12,
                 signal=True, settlement_delay=10, first_day=0):
    """Known synthetic signal: direction resolves, raw forecast is underconfident."""
    out=[]
    for day in range(first_day, first_day+days):
        for hour in range(hours):
            target=START+timedelta(days=day,hours=hour)
            yes=(day+hour)%2==0
            if signal:
                p=.63 if yes else .37
            else:
                p=.5
            out.append({
                "city":city,"lead_minutes":lead,
                "target_utc":target.isoformat(),
                "forecast_asof":(target-timedelta(minutes=lead)).isoformat(),
                "settlement_ts":(
                    target+timedelta(minutes=settlement_delay)).isoformat(),
                "probability_yes":p,"actual_yes":yes,
                "market_ticker":f"TEST-{city}-{lead}-{day}-{hour}",
            })
    return out


def test_v17_prefers_validated_calibration_and_scores_untouched_future():
    groups={
        ("chicago",30):observations(),
        ("miami",30):observations(city="miami"),
    }
    result=evaluate_v17(groups)
    a=result["groups"][0]
    assert result["status"]=="HISTORICAL_V17_EVALUATED"
    assert a["selection"] in ("LOCAL","POOLED")
    assert a["validation"]["hours"]>=24
    assert a["final_test"]["hours"]>=24
    assert a["final_test"]["candidate"]["brier"] < a["final_test"]["raw"]["brier"]
    assert a["final_test"]["candidate"]["log_loss"] < a["final_test"]["raw"]["log_loss"]
    assert a["research_verdict"] in ("RESEARCH_PASS","RESEARCH_INCONCLUSIVE")
    assert result["eligible_for_live_promotion"] is False
    assert result["real_orders_enabled"] is False
    assert a["model_parameters"] is not None


def test_v17_final_outcomes_cannot_change_the_model_or_selection():
    groups={("chicago",30):observations(),
            ("miami",30):observations(city="miami")}
    a=evaluate_v17(groups)["groups"][0]
    changed=copy.deepcopy(groups)
    cutoff=datetime.fromisoformat(a["final_first_target_utc"])
    for rows in changed.values():
        for row in rows:
            if datetime.fromisoformat(row["target_utc"])>=cutoff:
                row["actual_yes"]=not row["actual_yes"]
    b=evaluate_v17(changed)["groups"][0]
    assert a["selection"]==b["selection"]
    assert a["model_parameters"]==b["model_parameters"]
    assert a["validation"]==b["validation"]
    assert a["final_test"]["candidate"]!=b["final_test"]["candidate"]


def test_v17_does_not_promote_noise_or_overclaim_accuracy():
    result=evaluate_v17({("nyc",45):observations("nyc",45,signal=False)})
    row=result["groups"][0]
    assert row["selection"]=="RAW"
    assert row["research_verdict"]=="NO_CALIBRATION_EDGE"
    assert row["final_test"]["candidate"]==row["final_test"]["raw"]
    assert row["eligible_for_live_promotion"] is False
    assert result["calibration_certified"] is False


def test_v17_prohibits_future_settlements_as_training_evidence():
    groups={("chicago",30):observations(settlement_delay=90*24*60)}
    row=evaluate_v17(groups)["groups"][0]
    assert row["selection"]=="RAW"
    assert row["selection_reason"] in ("INSUFFICIENT_EARLIER_SETTLED_MARKETS",
                                      "NO_VALIDATED_CALIBRATION_GAIN")
    assert row["eligible_for_live_promotion"] is False


def test_v17_sparse_nyc_fails_closed():
    report=evaluate_v17({("nyc",45):observations("nyc",45,days=5,hours=10)})
    row=report["groups"][0]
    assert row["research_verdict"]=="INSUFFICIENT_CHRONOLOGICAL_EVIDENCE"
    assert row["final_test"]["candidate"]["brier"] is None
    assert row["eligible_for_live_promotion"] is False


def test_v17_invalid_duplicate_and_nonboolean_labels_fail_closed():
    rows=observations()
    rows.append(dict(rows[0]))
    result=evaluate_v17({("chicago",30):rows})
    assert result["groups"][0]["research_verdict"]=="INVALID_MARKET_EVIDENCE"
    rows=observations()
    rows[0]["actual_yes"]=1
    result=evaluate_v17({("chicago",30):rows})
    assert result["groups"][0]["research_verdict"]=="INVALID_MARKET_EVIDENCE"


def test_v17_candidate_pool_strictly_matches_forecast_horizon():
    groups={("chicago",30):observations(),
            ("miami",60):observations(city="miami",lead=60)}
    result=evaluate_v17(groups)
    assert result["groups"][0]["pooled_training_cities"]<=1
    assert result["groups"][1]["pooled_training_cities"]<=1


def test_v17_uses_only_v16_out_of_fold_probabilities_not_training_rows():
    cases=archive_index_cases(_fixture_points(days=12),
                              START+timedelta(days=12),lead_minutes=30)
    markets=[]
    for row in cases:
        target=datetime.fromisoformat(row["target_utc"])
        if target < START+timedelta(days=6):
            continue
        markets.append(contract(target=target,threshold=60.,
                                yes=row["observed_index_f"]>=60.))
    matched,_=match_historical_markets(cases,markets,"chicago")
    collector=[]
    report=compare_archived_models(matched,challenger="v14",
                                   oof_market_rows=collector)
    assert report["candidate"]["market_hours"]==len(collector)
    assert 0<len(collector)<len(cases)
    assert all(datetime.fromisoformat(r["forecast_asof"]) <
               datetime.fromisoformat(r["target_utc"]) for r in collector)
    assert all("probability_yes" in row and "actual_yes" in row
               for row in collector)
    assert all("observed_index_f" not in row for row in collector)
