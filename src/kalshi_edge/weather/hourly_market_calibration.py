"""Historical YES/NO calibration learned from earlier *settled* market results.

Training uses only previous out-of-fold temperature model predictions.
No market labels used to fit V13/V14 temperature coefficients. Calibration
remains retrospective, research-only and cannot activate live trading.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

MIN_MARKETS = 24
TEMPERATURES = (.65,.8,1.,1.25,1.5,1.8,2.)
BIASES = (-.30,-.15,0.,.15,.30)
EPS = 1e-8


def _utc(value: object) -> datetime:
    if not isinstance(value,str):
        raise ValueError("INVALID_MARKET_CALIBRATION_TIMESTAMP")
    dt=datetime.fromisoformat(value.replace("Z","+00:00"))
    if dt.utcoffset() is None:
        raise ValueError("UNZONED_MARKET_CALIBRATION_TIMESTAMP")
    return dt.astimezone(timezone.utc)


def _validate_row(row: dict) -> tuple[float,bool,datetime,datetime,datetime]:
    if not isinstance(row,dict) or type(row.get("actual_yes")) is not bool:
        raise ValueError("INVALID_CALIBRATION_EVIDENCE")
    p=row.get("probability_yes")
    if type(p) not in (int,float) or not math.isfinite(p) or not 0<=p<=1:
        raise ValueError("INVALID_CALIBRATION_EVIDENCE")
    cutoff=_utc(row["forecast_asof"])
    target=_utc(row["target_utc"])
    settled=_utc(row["settlement_ts"])
    if not cutoff<target<settled:
        raise ValueError("INVALID_CALIBRATION_EVIDENCE")
    return float(p),row["actual_yes"],cutoff,target,settled


def calibrated_probability(probability_yes: float,params: dict) -> float:
    if (type(probability_yes) not in (float,int) or
        not math.isfinite(probability_yes) or not 0<=probability_yes<=1 or
        not isinstance(params,dict) or
        type(params.get("temperature")) not in (int,float) or
        type(params.get("bias")) not in (int,float) or
        not math.isfinite(params["temperature"]) or
        not math.isfinite(params["bias"]) or
        not .60<=params["temperature"]<=2. or
        not -.30<=params["bias"]<=.30):
        raise ValueError("INVALID_MARKET_CALIBRATOR")
    p=max(EPS,min(1.-EPS,probability_yes))
    logit=math.log(p/(1.-p))/params["temperature"]+params["bias"]
    return max(EPS,min(1.-EPS,1./(1.+math.exp(-logit))))


def fit_market_calibrator(rows: list[dict]) -> dict:
    """Small predeclared grid; fit only using earlier settled markets."""
    if not isinstance(rows,list) or len(rows)<MIN_MARKETS:
        raise ValueError("INSUFFICIENT_CALIBRATION_MARKETS")
    samples=[_validate_row(row) for row in rows]
    if len({truth for _,truth,*_ in samples})!=2:
        raise ValueError("INSUFFICIENT_MARKET_OUTCOME_DIVERSITY")
    def loss(t,b):
        return (sum((calibrated_probability(p,{"temperature":t,"bias":b})-int(y))**2
                   for p,y,*_ in samples)/len(samples)
                +.002*(t-1.)**2+.001*b*b)
    _,temp,bias=min((loss(temp,bias),temp,bias)
                    for temp in TEMPERATURES for bias in BIASES)
    return {"temperature":temp,"bias":bias}


def evaluate_chronological_market_calibration(folds: list[list[dict]]) -> dict:
    result={
        "status":"INSUFFICIENT_PRIOR_SETTLED_MARKETS",
        "train_on":"PRIOR_OUT_OF_FOLD_SETTLED_MARKETS_ONLY",
        "test_on":"LATER_UNTOUCHED_FOLDS",
        "market_result_source":"RECONSTRUCTED_ARCHIVED_KALSHI_CONTRACTS",
        "calibration_certified":False,
        "eligible_for_live_promotion":False,
        "real_orders_enabled":False,
        "calibrated_market_hours":0,
        "brier_raw":None,"brier_calibrated":None,
        "log_loss_raw":None,"log_loss_calibrated":None,
        "folds":[],
    }
    try:
        seen=set()
        history=[]
        raw_scores=[]
        candidate_scores=[]
        raw_logs=[]
        candidate_logs=[]
        latest=None
        for fold in folds:
            if not isinstance(fold,list):
                raise ValueError("INVALID_CALIBRATION_EVIDENCE")
            if not fold:
                continue
            for row in fold:
                _,_,_,target,_=_validate_row(row)
                if target in seen or (latest is not None and target<=latest):
                    raise ValueError("INVALID_CALIBRATION_EVIDENCE")
                seen.add(target)
                latest=target
            first_cutoff=_utc(fold[0]["forecast_asof"])
            prior=[r for r in history if _utc(r["settlement_ts"])<=first_cutoff]
            # No fitted calibration from the current validation fold.
            parameters=None
            if len(prior)>=MIN_MARKETS:
                try:
                    parameters=fit_market_calibrator(prior)
                except ValueError as err:
                    if str(err)!="INSUFFICIENT_MARKET_OUTCOME_DIVERSITY":
                        raise
            result["folds"].append({
                "first_target_utc":fold[0]["target_utc"],
                "last_target_utc":fold[-1]["target_utc"],
                "prior_settled_markets":len(prior),
                "evaluated_markets":len(fold) if parameters is not None else 0,
                "parameters":parameters,
            })
            if parameters is not None:
                for row in fold:
                    probability,truth,*_=_validate_row(row)
                    raw=max(EPS,min(1-EPS,probability))
                    calibrated=calibrated_probability(probability,parameters)
                    raw_scores.append((raw-int(truth))**2)
                    candidate_scores.append((calibrated-int(truth))**2)
                    raw_logs.append(-math.log(raw if truth else 1.-raw))
                    candidate_logs.append(-math.log(calibrated if truth else 1.-calibrated))
            history.extend(fold)
        if candidate_scores:
            n=len(candidate_scores)
            result.update({
                "status":"HISTORICAL_MARKET_CALIBRATION_SCORED",
                "calibrated_market_hours":n,
                "brier_raw":round(sum(raw_scores)/n,6),
                "brier_calibrated":round(sum(candidate_scores)/n,6),
                "log_loss_raw":round(sum(raw_logs)/n,6),
                "log_loss_calibrated":round(sum(candidate_logs)/n,6),
            })
            result["historical_holdout_improved"]=(
                result["brier_calibrated"]<=result["brier_raw"]-.002 and
                result["log_loss_calibrated"]<=result["log_loss_raw"]-.002)
    except (ValueError,KeyError,TypeError,OverflowError,ZeroDivisionError):
        result.update({
            "status":"INVALID_CALIBRATION_EVIDENCE",
            "folds":[],"calibrated_market_hours":0,
            "brier_raw":None,"brier_calibrated":None,
            "log_loss_raw":None,"log_loss_calibrated":None})
    return result
