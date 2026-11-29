"""V17: sealed, retrospective market probability calibration comparison.

The V16 historical Index inputs have assumed publication times. V17 consumes
only its previously held-out market probabilities, never the original future
Index target or market labels as forecast features.

Three strictly chronological segments per city/lead:
  training --> model-choice validation --> untouched final test.
Local and same-lead multi-city pooled calibrators are chosen using ONLY the
middle segment. The chosen family is refitted before the final cutoff, then
frozen for the test. The final result NEVER changes a model choice.
No live promotion or orders regardless of retrospective score.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timezone

from .hourly_market_calibration import (
    MIN_MARKETS, _utc, _validate_row,
    calibrated_probability, fit_market_calibrator,
)

MIN_LOCAL_TRAIN = 48
MIN_POOLED_TRAIN = 96
MIN_VALIDATION = 24
MIN_FINAL_TEST = 24
MIN_VALIDATION_DAYS = 2
MIN_FINAL_DAYS = 3
MIN_DAYS_TO_SPLIT = 8
MIN_BRIER_GAIN = .002
MIN_LOG_LOSS_GAIN = .005
MIN_POSITIVE_DAYS = .60
EPS = 1e-8


def _empty_scores() -> dict:
    return {
        "hours":0,"days":0,"brier":None,
        "log_loss":None,"direction_accuracy":None,
    }


def _empty_group(city: str,lead: int,verdict: str) -> dict:
    return {
        "city":city,"lead_minutes":lead,
        "research_verdict":verdict,
        "selection":"RAW","selection_reason":verdict,
        "model_parameters":None,
        "validation":{"hours":0,"days":0,"candidates":{}},
        "final_first_target_utc":None,
        "final_test":{
            "hours":0,"days":0,"raw":_empty_scores(),
            "candidate":_empty_scores(),"brier_gain":None,
            "log_loss_gain":None,"positive_day_fraction":None,
        },
        "pooled_training_cities":0,
        "eligible_for_live_promotion":False,
        "calibration_certified":False,
    }


def _ordered_cases(key: tuple[str,int], rows: list[dict]) -> list[dict]:
    city,lead=key
    if (not isinstance(city,str) or not city or
            type(lead) is not int or lead not in (5,15,30,45,60) or
            not isinstance(rows,list)):
        raise ValueError("INVALID_V17_GROUP")
    ordered=sorted(rows,key=lambda r:_utc(r["target_utc"]))
    used=set()
    for row in ordered:
        if (not isinstance(row,dict) or row.get("city")!=city or
                row.get("lead_minutes")!=lead or
                not isinstance(row.get("market_ticker"),str) or
                not row["market_ticker"]):
            raise ValueError("INVALID_V17_MARKET_ROW")
        p,y,asof,target,settled=_validate_row(row)
        if target in used:
            raise ValueError("DUPLICATE_V17_MARKET_HOUR")
        if (target-asof).total_seconds()!=lead*60:
            raise ValueError("INVALID_V17_FORECAST_LEAD")
        used.add(target)
    return ordered


def _prior(rows: list[dict], asof: datetime) -> list[dict]:
    # An exchange settlement timestamp is not necessarily original local
    # receipt; original source timing remains explicitly unverified.
    return [row for row in rows
            if _utc(row["target_utc"])<asof
            and _utc(row["settlement_ts"])<=asof]


def _day(row: dict) -> date:
    return _utc(row["target_utc"]).date()


def _predict(p: float,params: dict | None) -> float:
    return (max(EPS,min(1.-EPS,p)) if params is None
            else calibrated_probability(p,params))


def _score(rows: list[dict],params: dict | None) -> dict:
    if not rows:
        return _empty_scores()
    loss_brier=loss_log=correct=0.
    for row in rows:
        p,actual,*_=_validate_row(row)
        q=_predict(p,params)
        loss_brier+=(q-float(actual))**2
        loss_log+=-math.log(q if actual else 1.-q)
        correct+=int((q>=.5)==actual)
    n=len(rows)
    return {
        "hours":n,
        "days":len({_day(row) for row in rows}),
        "brier":round(loss_brier/n,6),
        "log_loss":round(loss_log/n,6),
        "direction_accuracy":round(correct/n,6),
    }


def _daily_consistency(rows: list[dict],params: dict) -> float | None:
    by_day: dict[date,list[dict]]={}
    for row in rows:
        by_day.setdefault(_day(row),[]).append(row)
    if not by_day:
        return None
    good=0
    for one_day in by_day.values():
        raw=_score(one_day,None)
        candidate=_score(one_day,params)
        if (candidate["brier"] < raw["brier"] and
                candidate["log_loss"] < raw["log_loss"]):
            good+=1
    return round(good/len(by_day),6)


def _difference(raw: dict,candidate: dict) -> tuple[float,float]:
    return (round(raw["brier"]-candidate["brier"],6),
            round(raw["log_loss"]-candidate["log_loss"],6))


def _validation_pass(raw: dict,calibrated: dict,days: float | None) -> bool:
    return (
        raw["hours"]>=MIN_VALIDATION and
        raw["days"]>=MIN_VALIDATION_DAYS and
        raw["hours"]==calibrated["hours"] and
        raw["brier"]-calibrated["brier"]>=MIN_BRIER_GAIN and
        raw["log_loss"]-calibrated["log_loss"]>=MIN_LOG_LOSS_GAIN and
        days is not None and days>=MIN_POSITIVE_DAYS
    )


def _split_group(rows: list[dict]) -> tuple[list[dict],list[dict],list[dict]] | None:
    days=sorted({_day(row) for row in rows})
    if len(days)<MIN_DAYS_TO_SPLIT:
        return None
    i=int(len(days)*.55)
    j=int(len(days)*.80)
    if i<1 or j<=i or j>=len(days):
        return None
    start_val=days[i]
    start_test=days[j]
    early=[row for row in rows if _day(row)<start_val]
    validation=[row for row in rows if start_val<=_day(row)<start_test]
    final=[row for row in rows if _day(row)>=start_test]
    if (len(validation)<MIN_VALIDATION or
            len({_day(r) for r in validation})<MIN_VALIDATION_DAYS or
            len(final)<MIN_FINAL_TEST or
            len({_day(r) for r in final})<MIN_FINAL_DAYS):
        return None
    return early,validation,final


def evaluate_v17(groups: dict[tuple[str,int],list[dict]]) -> dict:
    """Select on historical middle period; evaluate sealed final market dates.

    Each city/lead has its own chronological date split. Pooled models use
    ONLY same-lead cities' market settlements strictly prior to that city's
    cutoff, even if another city's data occupy different calendar windows.
    """
    report={
        "mode":"WEATHEREDGE_V17_SELECTIVE_SEALED_FINAL_MARKET_BACKTEST",
        "status":"INSUFFICIENT_V17_EVALUATION",
        "evidence_tier":"HISTORICAL_INDEX_RECONSTRUCTION_UNCERTIFIED",
        "selection_rule":"OLDER_TRAIN_MIDDLE_VALIDATION_FINAL_SEALED",
        "original_publication_times_verified":False,
        "market_metadata_first_receipt_verified":False,
        "eligible_for_live_promotion":False,
        "calibration_certified":False,"real_orders_enabled":False,
        "groups":[],
    }
    if not isinstance(groups,dict):
        raise ValueError("INVALID_V17_GROUPS")
    ordered={}
    invalid={}
    for key,rows in groups.items():
        if (not isinstance(key,tuple) or len(key)!=2 or
                not isinstance(key[0],str) or type(key[1]) is not int):
            raise ValueError("INVALID_V17_GROUP_KEY")
        try:
            ordered[key]=_ordered_cases(key,rows)
        except (ValueError,KeyError,TypeError,OverflowError) as exc:
            invalid[key]=str(exc)[:120]

    for key in sorted(groups):
        city,lead=key
        if key in invalid:
            bad=_empty_group(city,lead,"INVALID_MARKET_EVIDENCE")
            bad["selection_reason"]=invalid[key]
            report["groups"].append(bad)
            continue
        partition=_split_group(ordered[key])
        if partition is None:
            report["groups"].append(
                _empty_group(city,lead,"INSUFFICIENT_CHRONOLOGICAL_EVIDENCE"))
            continue
        _,validation,final=partition
        first_val=min(_utc(row["forecast_asof"]) for row in validation)
        first_final=min(_utc(row["forecast_asof"]) for row in final)
        pool=[row for other_key,rows in ordered.items()
              if other_key[1]==lead for row in rows]
        by_name={
            "LOCAL":_prior(ordered[key],first_val),
            "POOLED":_prior(pool,first_val),
        }
        pooled_cities=len({row["city"] for row in by_name["POOLED"]})
        raw_val=_score(validation,None)
        choices={}
        for name,train in by_name.items():
            minimum=(MIN_LOCAL_TRAIN if name=="LOCAL"
                     else MIN_POOLED_TRAIN)
            if (len(train)<minimum or
                    (name=="POOLED" and pooled_cities<2)):
                continue
            try:
                params=fit_market_calibrator(train)
            except ValueError:
                continue
            cand=_score(validation,params)
            days=_daily_consistency(validation,params)
            brier,log_gain=_difference(raw_val,cand)
            choices[name]={
                "training_markets":len(train),
                "validation":cand,
                "brier_gain":brier,
                "log_loss_gain":log_gain,
                "positive_day_fraction":days,
                "passed":_validation_pass(raw_val,cand,days),
                "parameters":params,
            }
        passing=[name for name,info in choices.items() if info["passed"]]
        selected="RAW"
        if passing:
            # Only prior validation matters. Favor lower-complexity pooled
            # if its Brier is within .002 of the best validation model.
            passing.sort(key=lambda name:(
                choices[name]["validation"]["brier"],
                choices[name]["validation"]["log_loss"],name))
            selected=passing[0]
            if ("POOLED" in passing and selected=="LOCAL" and
                    choices["POOLED"]["validation"]["brier"]<=
                    choices["LOCAL"]["validation"]["brier"]+.002 and
                    choices["POOLED"]["validation"]["log_loss"]<=
                    choices["LOCAL"]["validation"]["log_loss"]+.005):
                selected="POOLED"
        why=("VALIDATION_GATE_PASSED" if selected!="RAW"
             else "INSUFFICIENT_EARLIER_SETTLED_MARKETS"
             if not choices else "NO_VALIDATED_CALIBRATION_GAIN")
        refit_rows=(_prior(ordered[key],first_final) if selected=="LOCAL"
                    else _prior(pool,first_final) if selected=="POOLED"
                    else [])
        params=None
        if selected!="RAW":
            try:
                params=fit_market_calibrator(refit_rows)
            except ValueError:
                selected="RAW"
                why="CANNOT_REFIT_BEFORE_FINAL_CUTOFF"
        raw_final=_score(final,None)
        calibrated_final=_score(final,params)
        gain_brier,gain_log=_difference(raw_final,calibrated_final)
        days=_daily_consistency(final,params) if params is not None else None
        if selected=="RAW":
            verdict="NO_CALIBRATION_EDGE"
        elif (raw_final["days"]>=MIN_FINAL_DAYS and
              gain_brier>=MIN_BRIER_GAIN and
              gain_log>=MIN_LOG_LOSS_GAIN and
              days is not None and days>=MIN_POSITIVE_DAYS):
            verdict="RESEARCH_PASS"
        else:
            verdict="RESEARCH_INCONCLUSIVE"
        report["groups"].append({
            **_empty_group(city,lead,verdict),
            "research_verdict":verdict,
            "selection":selected,
            "selection_reason":why,
            "model_parameters":params,
            "pooled_training_cities":pooled_cities,
            "validation":{
                "hours":raw_val["hours"],"days":raw_val["days"],
                "raw":raw_val,
                "candidates":choices,
                "selected_from":"MIDDLE_DATES_ONLY",
            },
            "final_first_target_utc":final[0]["target_utc"],
            "final_test":{
                "hours":raw_final["hours"],"days":raw_final["days"],
                "raw":raw_final,"candidate":calibrated_final,
                "brier_gain":gain_brier,"log_loss_gain":gain_log,
                "positive_day_fraction":days,
            },
            "training_cutoff_utc":first_val.isoformat(),
            "final_fit_cutoff_utc":first_final.isoformat(),
            "final_fit_rows":len(refit_rows),
        })
    report["evaluated_groups"]=sum(
        group["final_test"]["hours"]>=MIN_FINAL_TEST
        for group in report["groups"])
    report["research_pass_groups"]=sum(
        group["research_verdict"]=="RESEARCH_PASS"
        for group in report["groups"])
    if report["evaluated_groups"]:
        report["status"]="HISTORICAL_V17_EVALUATED"
    return report
