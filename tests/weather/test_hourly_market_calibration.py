"""Train market probability calibration ONLY on older, settled out-of-fold contracts."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math

from kalshi_edge.weather.hourly_market_calibration import (
    fit_market_calibrator, calibrated_probability,
    evaluate_chronological_market_calibration,
)

UTC=timezone.utc
START=datetime(2026,9,1,tzinfo=UTC)


def record(hour, *, yes=None, probability=None, settled_at=None):
    at=START+timedelta(hours=hour)
    p=(.22+.58*(math.sin(hour*.36)+1)/2) if probability is None else probability
    truth=(math.sin(hour*.36+.5)>0) if yes is None else yes
    return {
        "target_utc":at.isoformat(),
        "forecast_asof":(at-timedelta(minutes=30)).isoformat(),
        "settlement_ts":(at+timedelta(minutes=10)).isoformat()
          if settled_at is None else settled_at,
        "probability_yes":p,
        "actual_yes":truth,
    }


def test_calibration_fit_finite_bounded_not_trained_on_future():
    older=[record(i) for i in range(50)]
    params=fit_market_calibrator(older)
    assert .60<=params["temperature"]<=2.0
    assert abs(params["bias"])<=.30
    assert 0<calibrated_probability(.10,params)<1
    assert 0<calibrated_probability(.90,params)<1


def test_first_validation_fold_unaffected_by_later_outcomes():
    blocks=[[record(i) for i in range(k,k+24)]
            for k in (0,24,48,72)]
    report=evaluate_chronological_market_calibration(blocks)
    assert report["calibrated_market_hours"]>=24
    assert report["brier_raw"] is not None
    assert report["brier_calibrated"] is not None
    changed=[[dict(v) for v in fold] for fold in blocks]
    for row in changed[-1]:
        row["actual_yes"]=not row["actual_yes"]
    second=evaluate_chronological_market_calibration(changed)
    assert report["folds"][1]["parameters"]==second["folds"][1]["parameters"]
    assert report["folds"][2]["parameters"]==second["folds"][2]["parameters"]


def test_settlement_receipt_after_cutoff_must_never_be_training_data():
    initial=[[record(i) for i in range(k,k+24)] for k in (0,24,48)]
    baseline=evaluate_chronological_market_calibration(initial)
    delayed=[[dict(r) for r in fold] for fold in initial]
    for r in delayed[0]:
        r["settlement_ts"]=(START+timedelta(days=20)).isoformat()
    report=evaluate_chronological_market_calibration(delayed)
    assert report["calibrated_market_hours"]<baseline["calibrated_market_hours"]


def test_no_prior_markets_never_claims_calibration_accuracy():
    report=evaluate_chronological_market_calibration(
        [[record(i) for i in range(24)]])
    assert report["status"]=="INSUFFICIENT_PRIOR_SETTLED_MARKETS"
    assert report["calibrated_market_hours"]==0
    assert report["brier_calibrated"] is None
    assert report["eligible_for_live_promotion"] is False
    assert report["calibration_certified"] is False


def test_actual_outcomes_are_required_and_never_inferred_from_temperature():
    rows=[[record(i) for i in range(k,k+24)] for k in (0,24,48)]
    rows[0][0]["actual_yes"]=None
    report=evaluate_chronological_market_calibration(rows)
    assert report["status"]=="INVALID_CALIBRATION_EVIDENCE"
    assert report["calibrated_market_hours"]==0
