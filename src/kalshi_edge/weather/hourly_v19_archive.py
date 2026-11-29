"""Historical V19 LAMP + ASOS replay, separate from prospective evidence."""
from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import io
import json
import math
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from .hourly_v19 import config_members, station_prediction, utc
from .hourly_physics import API, parse_calibrations, select_calibration
from .hourly_ensemble_challenger import scores
from .hourly_v20_regime import fit_weights, weight_for
from .hourly_v21_tendency import tendency, tendency_forecast, fit_tendency
from .hourly_v24_residual import fit_residual, forecast_residual, predict_residual, features as residual_features
from .hourly_v25_distribution import fit_distribution, calibrated_forecast
from .hourly_v26_pooled import training_pool, fit_pooled, forecast_pooled, features as pooled_features
from .hourly_v27_nonlinear import fit_nonlinear, forecast_nonlinear, balanced_metrics
from .hourly_v28_direct import fit_direct, forecast_direct, features as direct_features
from .hourly_v29_walkforward import walkforward, VERSIONS
from .hourly_v30_coverage import choose_blend
from .hourly_v23_fast import (observed_delta, fit_fast, forecast_fast,
    coverage as fast_coverage, write_pairs, read_pairs, canonical as fast_canonical)
from .hourly_v22_nwp import FieldArchive, nwp_delta, fit_nwp, forecast_nwp, family_delta
from .hourly_physics import AWC, parse_station_coordinates
from .hourly_fast_cache import recover_asos
from .hourly import CITIES
from .hourly_historical_backtest import LEAD_MINUTES
from .hourly_historical_markets import run_market_backtest

IEM="https://mesonet.agron.iastate.edu/cgi-bin/request"
MOS_DELAY=timedelta(minutes=90)
ASOS_DELAY=timedelta(minutes=10)
MAX_BYTES=40_000_000
UTC=timezone.utc


def archive_time(s):
    # Both IEM CSV endpoints document UTC for the requested fields.
    d=datetime.fromisoformat(s.replace("Z","+00:00"))
    return d.replace(tzinfo=UTC) if d.utcoffset() is None else d.astimezone(UTC)


def temperature(s):
    try:
        x=float(s)
        return x if math.isfinite(x) and -129<=x<=140 else None
    except (ValueError,TypeError):
        return None


def parse_mos(raw, station):
    reader=csv.DictReader(io.StringIO(raw.lstrip("\ufeff")))
    if not {"station","model","runtime","ftime","tmp"}<=set(reader.fieldnames or []):
        raise ValueError("IEM_MOS_SCHEMA")
    by_target=defaultdict(dict)
    conflicts=set()
    for r in reader:
        if r["station"]!=station or r["model"]!="LAV":
            raise ValueError("IEM_MOS_IDENTITY")
        x=temperature(r["tmp"])
        if x is None:
            continue
        run,target=archive_time(r["runtime"]),archive_time(r["ftime"])
        if not run<target<=run+timedelta(hours=40) or target.minute or target.second or target.microsecond:
            continue
        old=by_target[target].get(run)
        if old is not None and old!=x:
            conflicts.add((target,run))
        by_target[target][run]=x
    for target,run in conflicts:
        by_target[target].pop(run,None)
    return dict(by_target)


def parse_asos(raw, stations):
    reader=csv.DictReader(io.StringIO(raw.lstrip("\ufeff")))
    if not {"station","valid","tmpf"}<=set(reader.fieldnames or []):
        raise ValueError("IEM_ASOS_SCHEMA")
    observed=defaultdict(dict)
    conflicts=set()
    for r in reader:
        sid=r["station"]
        if len(sid)==3:
            sid="K"+sid
        if sid not in stations:
            raise ValueError("IEM_ASOS_IDENTITY")
        x=temperature(r["tmpf"])
        if x is None:
            continue
        event=archive_time(r["valid"])
        if event in observed[sid] and observed[sid][event]!=x:
            conflicts.add((sid,event))
        observed[sid][event]=x
    for sid,event in conflicts:
        observed[sid].pop(event,None)
    return {sid:sorted(v.items()) for sid,v in observed.items()}


def make_evidence(row,timeline,mos,obs,*,mos_delay=MOS_DELAY,asos_delay=ASOS_DELAY):
    asof,target=utc(row["asof"]),utc(row["target_utc"])
    cfg=select_calibration(timeline,target,asof)
    if cfg is None or cfg["version"]!=row["source_config_version"]:
        raise ValueError("NO_MATCHING_HISTORICAL_CONFIGURATION")
    members,_,_=config_members(cfg)
    available=[mos.get(s[:-2],{}).get(target,{}) for s in members]
    common=set.intersection(*(set(x) for x in available))
    valid=[run for run in common if run+mos_delay<=asof and asof-run<=timedelta(hours=6)
           and asof-(run+mos_delay)<=timedelta(hours=3)]
    if not valid:
        raise ValueError("NO_COMPLETE_LAMP_CYCLE")
    run=max(valid)
    kelvin={s:(mos[s[:-2]][target][run]-32.)/1.8+273.15 for s in members}
    observations={}
    for s in members:
        history=obs.get(s[:-2],[])
        end=bisect.bisect_right(history,(asof-asos_delay,math.inf))
        start=bisect.bisect_left(history,(asof-timedelta(hours=3,minutes=30),-math.inf))
        observations[s]=[dict(event=t.isoformat(),received=(t+asos_delay).isoformat(),temp_f=v)
                         for t,v in history[start:end]]
    return dict(config=cfg,fields={"LAMP":dict(run=run.isoformat(),
        received=(run+mos_delay).isoformat(),kelvin=kelvin)},observations=observations,
        asof=row["asof"],target=row["target_utc"],current_index_f=row["current"],
        incumbent_sigma_f=row["sigma"])


def probability(mean,sigma,strike):
    return .5*math.erfc((strike-mean)/(math.sqrt(2)*sigma))


def mixture(row,pred,w):
    mu=(1-w)*row["mean"]+w*pred["mean_f"]
    variance=(1-w)*(row["sigma"]**2+(row["mean"]-mu)**2)+w*(pred["sigma_f"]**2+(pred["mean_f"]-mu)**2)
    return dict(row,mean=mu,sigma=math.sqrt(variance),
        p=(1-w)*row["p"]+w*probability(pred["mean_f"],pred["sigma_f"],row["strike"]))


def score_group(pairs, *, pool=None, city=None, lead=None, boundaries=None, audit=False):
    pairs=sorted(pairs,key=lambda pair:utc(pair[0]["target_utc"]))
    result=dict(status="INSUFFICIENT_EVIDENCE",matched_hours=len(pairs),
                eligible_for_live_promotion=False,real_orders_enabled=False)
    if not pairs:
        return result
    times=[utc(r["target_utc"]) for r,_ in pairs]
    if len(set(times))!=len(times) or any(not utc(r["asof"])<utc(r["target_utc"])<=utc(r["checked_at"]) or
        r["outcome"]!=int(r["actual"]>=r["strike"]) for r,_ in pairs):
        raise ValueError("INVALID_HISTORICAL_PAIR")
    result["all_matched_descriptive"]={
        "incumbent":scores([r for r,_ in pairs]),
        "fixed_v19":scores([mixture(r,p,1.) for r,p in pairs])}
    n=len(pairs)
    if boundaries is None:
        i=int(.6*n);j=int(.8*n)
        if i<48 or j-i<24 or n-j<24:
            return result
        train_cutoff=utc(pairs[i][0]["asof"])
        selection_cutoff=utc(pairs[j][0]["asof"])
    else:
        vs,ts,train_cutoff,selection_cutoff=boundaries
        i=sum(t<vs for t in times);j=sum(t<ts for t in times)
        if i<48 or j-i<24 or n-j<1:
            return result
        if not (train_cutoff<=vs<ts and train_cutoff<=selection_cutoff<=ts
                and train_cutoff<=min(utc(r["asof"]) for r,p in pairs[i:j])
                and selection_cutoff<=min(utc(r["asof"]) for r,p in pairs[j:])):
            raise ValueError("INVALID_WALKFORWARD_BOUNDARIES")
    train=[(r,p) for r,p in pairs[:i] if utc(r["checked_at"])<=train_cutoff]
    validation=[(r,p) for r,p in pairs[i:j] if utc(r["checked_at"])<=selection_cutoff]
    final=pairs[j:]
    if len(train)<48 or len(validation)<24:
        return result
    def metric_set(data,w):
        return scores([mixture(r,p,w) for r,p in data])
    # Train a conservative blend weight; validation can only accept or reject it.
    weights=(0.,.1,.25,.5,.75,1.)
    fitted=min(weights,key=lambda w:(metric_set(train,w)["brier"],w))
    v0,v1=metric_set(validation,0.),metric_set(validation,fitted)
    selected=fitted if v1["brier"]<v0["brier"] and v1["log_loss"]<v0["log_loss"] else 0.
    old,fixed,blend=(metric_set(final,w) for w in (0.,1.,selected))
    # V20 uses exactly the V19 partitions. Learn on training outcomes only.
    # Select between the regime model and the existing V19 adaptive blend
    # without inspecting any final-test outcomes.
    regime=fit_weights(train,fitted)
    def regime_scores(data):
        return scores([mixture(r,p,weight_for(r,p,regime)) for r,p in data])
    rv=regime_scores(validation)
    bv=metric_set(validation,selected)
    accepted=(rv["brier"]<bv["brier"] and rv["log_loss"]<bv["log_loss"]
              and rv["accuracy"]>=bv["accuracy"])
    raw_regime=regime_scores(final)
    v20=raw_regime if accepted else blend
    result["v20_regime"]={
        "status":"RESEARCH_SCORED","fit":regime,
        "validation_regime":rv,"validation_v19_blend":bv,
        "selected":"REGIME" if accepted else "V19_BLEND",
        "raw_regime_final":raw_regime,"selected_final":v20,
        "eligible_for_live_promotion":False,"real_orders_enabled":False,
        "verdict":"IMPROVED_V19_BLEND" if v20["brier"]<blend["brier"]
            and v20["log_loss"]<blend["log_loss"] and v20["accuracy"]>=blend["accuracy"]
            else "NO_CLEAR_IMPROVEMENT",
    }
    # Fit using only eligible training labels; select versus the earlier
    # validation-selected V20 policy. Missing tendencies keep that policy.
    w21=fit_tendency(train)
    def v20_forecast(r,p):
        return mixture(r,p,weight_for(r,p,regime) if accepted else selected)
    def v21_forecast(r,p):
        if p.get("v21_delta_f") is None:
            return v20_forecast(r,p)
        return tendency_forecast(r,p,w21)
    v20_validation=rv if accepted else bv
    v21_validation=scores([v21_forecast(r,p) for r,p in validation])
    available=lambda data:sum(p.get("v21_delta_f") is not None for _,p in data)
    use21=(w21>0 and available(validation)>=24 and
        v21_validation["brier"]<v20_validation["brier"] and
        v21_validation["log_loss"]<v20_validation["log_loss"] and
        v21_validation["accuracy"]>=v20_validation["accuracy"])
    raw21=scores([v21_forecast(r,p) for r,p in final])
    chosen21=raw21 if use21 else v20
    result["v21_tendency"]={
        "status":"RESEARCH_SCORED","selected":"TENDENCY" if use21 else "V20",
        "fitted_weight":w21,"train_available":available(train),
        "validation_available":available(validation),"final_available":available(final),
        "validation_v20":v20_validation,"validation_tendency":v21_validation,
        "raw_final":raw21,"selected_final":chosen21,
        "eligible_for_live_promotion":False,"real_orders_enabled":False,
    }
    def base21(r,p):
        return v21_forecast(r,p) if use21 else v20_forecast(r,p)
    def triples(data):
        return [(r,p,base21(r,p)) for r,p in data]
    if any("v23_obs_delta_f" in p for _,p in pairs):
        fit23=fit_fast(triples(train))
        def covered23(data):
            return sum(fast_coverage(p,fit23) for _,p in data)
        def score23(data):
            return scores([forecast_fast(r,p,b,fit23) for r,p,b in triples(data)])
        val21=scores([base21(r,p) for r,p in validation])
        val23=score23(validation)
        accept23=(fit23["weight"]>0 and covered23(validation)>=24 and
            val23["brier"]<val21["brier"] and val23["log_loss"]<val21["log_loss"]
            and val23["accuracy"]>=val21["accuracy"])
        raw23=score23(final)
        result["v23_fast"]={
            "fit":fit23,"selected":"ASOS_LAMP" if accept23 else "V21",
            "validation_v21":val21,"validation_fast":val23,
            "raw_final":raw23,"selected_final":raw23 if accept23 else chosen21,
            "train_available":covered23(train),"validation_available":covered23(validation),
            "final_available":covered23(final),
            "eligible_for_live_promotion":False,"real_orders_enabled":False}
        # Fit the new temperature model on training labels, independent of
        # earlier validation-selected policies. Compare the fixed blend
        # against V23 on exactly its original validation and final rows.
        fit24=fit_residual(train)
        def base23(r,p):
            base=base21(r,p)
            return forecast_fast(r,p,base,fit23) if accept23 else base
        def score24(data):
            return scores([forecast_residual(r,p,base23(r,p),fit24) for r,p in data])
        def covered24(data):
            return sum(residual_features(r,p) is not None for r,p in data)
        val_base23=val23 if accept23 else val21
        val24=score24(validation)
        accepted24=(fit24["status"]=="FITTED" and covered24(validation)>=24 and
            val24["brier"]<val_base23["brier"] and val24["log_loss"]<val_base23["log_loss"]
            and val24["accuracy"]>=val_base23["accuracy"])
        raw24=score24(final)
        result["v24_residual"]={
            "fit":fit24,"selected":"ROBUST_RIDGE" if accepted24 else "V23",
            "validation_v23":val_base23,"validation_residual":val24,
            "raw_final":raw24,"selected_final":raw24 if accepted24 else result["v23_fast"]["selected_final"],
            "validation_available":covered24(validation),"final_available":covered24(final),
            "eligible_for_live_promotion":False,"real_orders_enabled":False}
        # Probability calibration uses only earlier out-of-fit temperature
        # residuals from the training partition, never validation/final labels.
        fit25=fit_distribution(train,fit_residual,predict_residual)
        def base24(r,p):
            base=base23(r,p)
            return forecast_residual(r,p,base,fit24) if accepted24 else base
        def score25(data):
            return scores([calibrated_forecast(r,predict_residual(r,p,fit24),base24(r,p),fit25)
                           for r,p in data])
        val_base24=val24 if accepted24 else val_base23
        val25=score25(validation)
        accept25=(fit25["status"]=="FITTED" and covered24(validation)>=24 and
            val25["brier"]<val_base24["brier"] and val25["log_loss"]<val_base24["log_loss"]
            and val25["accuracy"]>=val_base24["accuracy"])
        raw25=score25(final)
        result["v25_distribution"]={
            "fit":fit25,"selected":"EMPIRICAL_ERRORS" if accept25 else "V24",
            "validation_v24":val_base24,"validation_distribution":val25,
            "raw_final":raw25,"selected_final":raw25 if accept25 else result["v24_residual"]["selected_final"],
            "eligible_for_live_promotion":False,"real_orders_enabled":False}
        if pool is not None:
            # All pooled donors are earlier than their city's first held-out
            # hour; also enforce this group's original training cutoff.
            fit26=fit_pooled(pool,train_cutoff)
            def base25(r,p):
                base=base24(r,p)
                return calibrated_forecast(r,predict_residual(r,p,fit24),base,fit25) if accept25 else base
            def score26(data):
                return scores([forecast_pooled(city,lead,r,p,base25(r,p),fit26) for r,p in data])
            def covered26(data):
                return sum(pooled_features(city,lead,r,p) is not None for r,p in data)
            val_base25=val25 if accept25 else val_base24
            val26=score26(validation)
            accept26=(fit26["status"]=="FITTED" and covered26(validation)>=24 and
                val26["brier"]<val_base25["brier"] and val26["log_loss"]<val_base25["log_loss"]
                and val26["accuracy"]>=val_base25["accuracy"])
            raw26=score26(final)
            result["v26_pooled"]={
                "fit":fit26,"selected":"POOLED_RIDGE" if accept26 else "V25",
                "validation_v25":val_base25,"validation_pooled":val26,
                "raw_final":raw26,"selected_final":raw26 if accept26 else result["v25_distribution"]["selected_final"],
                "final_available":covered26(final),"eligible_for_live_promotion":False,"real_orders_enabled":False}
            # The nonlinear challenger has a fixed basis and uses exactly the
            # same donor pool and training cutoff as V26.
            fit27=fit_nonlinear(pool,train_cutoff)
            def base26(r,p):
                base=base25(r,p)
                return forecast_pooled(city,lead,r,p,base,fit26) if accept26 else base
            def candidate27(r,p):
                return forecast_nonlinear(city,lead,r,p,base26(r,p),fit27)
            val_base26=val26 if accept26 else val_base25
            val27=scores([candidate27(r,p) for r,p in validation])
            accept27=(fit27["status"]=="FITTED" and covered26(validation)>=24 and
                val27["brier"]<val_base26["brier"] and val27["log_loss"]<val_base26["log_loss"]
                and val27["accuracy"]>=val_base26["accuracy"])
            raw27=[candidate27(r,p) for r,p in final]
            old27=[base26(r,p) for r,p in final]
            selected27=raw27 if accept27 else old27
            result["v27_nonlinear"]={
                "fit":fit27,"selected":"NONLINEAR_RIDGE" if accept27 else "V26",
                "validation_v26":val_base26,"validation_nonlinear":val27,
                "raw_final":scores(raw27),"selected_final":scores(selected27),
                "paired_settlement_rows":[dict(city=city,lead_minutes=lead,
                    target_utc=r["target_utc"],outcome=r["outcome"],
                    old_p=old["p"],new_p=new["p"])
                    for (r,p),old,new in zip(final,old27,selected27)],
                "eligible_for_live_promotion":False,"real_orders_enabled":False}
            # Direct contract probability model, fitted on protected donor
            # labels at the original cutoff. No temperature-distribution fit.
            fit28=fit_direct(pool,train_cutoff)
            def base27(r,p):
                return candidate27(r,p) if accept27 else base26(r,p)
            def candidate28(r,p):
                return forecast_direct(city,lead,r,p,base27(r,p),fit28)
            val_base27=val27 if accept27 else val_base26
            val28=scores([candidate28(r,p) for r,p in validation])
            covered28=sum(direct_features(city,lead,r,p) is not None for r,p in validation)
            accept28=(fit28["status"]=="FITTED" and covered28>=24 and
                val28["brier"]<val_base27["brier"] and val28["log_loss"]<val_base27["log_loss"]
                and val28["accuracy"]>=val_base27["accuracy"])
            raw28=[candidate28(r,p) for r,p in final]
            chosen28=raw28 if accept28 else selected27
            result["v28_direct"]={
                "fit":fit28,"selected":"DIRECT_LOGISTIC" if accept28 else "V27",
                "validation_v27":val_base27,"validation_direct":val28,
                "raw_final":scores(raw28),"selected_final":scores(chosen28),
                "paired_settlement_rows":[dict(city=city,lead_minutes=lead,
                    target_utc=r["target_utc"],outcome=r["outcome"],
                    old_p=old["p"],new_p=new["p"])
                    for (r,p),old,new in zip(final,selected27,chosen28)],
                "eligible_for_live_promotion":False,"real_orders_enabled":False}
            if audit:
                def base28(r,p):
                    return candidate28(r,p) if accept28 else base27(r,p)
                def blend30(r,p):
                    baseline=base24(r,p)
                    return dict(baseline,p=.5*baseline["p"]+.5*base28(r,p)["p"])
                val30=scores([blend30(r,p) for r,p in validation])
                use30=choose_blend(val_base24,val30)
                result["v30_validation_policy"]={
                    "selected":"V24_V28_EQUAL_BLEND" if use30 else "V24",
                    "validation_v24":val_base24,"validation_blend":val30,
                    "eligible_for_live_promotion":False}
                result["v40_validation_rows"]=[
                    dict(city=city,lead_minutes=lead,target_utc=r["target_utc"],
                         asof=r["asof"],checked_at=r["checked_at"],outcome=r["outcome"],probabilities={
                            "V24":base24(r,p)["p"],
                            "V30":blend30(r,p)["p"] if use30 else base24(r,p)["p"]})
                    for r,p in validation]
                result["walkforward_rows"]=[
                    dict(city=city,lead_minutes=lead,target_utc=r["target_utc"],outcome=r["outcome"],
                         v30_probability=(blend30(r,p)["p"] if use30 else base24(r,p)["p"]),
                         probabilities={"V14":r["p"],"V19":mixture(r,p,selected)["p"],
                            "V20":v20_forecast(r,p)["p"],"V21":base21(r,p)["p"],
                            "V23":base23(r,p)["p"],"V24":base24(r,p)["p"],
                            "V25":base25(r,p)["p"],"V26":base26(r,p)["p"],
                            "V27":old["p"],"V28":new["p"]})
                    for (r,p),old,new in zip(final,selected27,chosen28)]
    if any("v22_deltas" in p for _,p in pairs):
        fit22=fit_nwp(triples(train))
        def covered(data):
            return sum(family_delta(p,fit22["family"]) is not None for _,p in data)
        def score22(data):
            return scores([forecast_nwp(r,p,b,fit22) for r,p,b in triples(data)])
        val21=scores([base21(r,p) for r,p in validation])
        val22=score22(validation)
        accepted22=(fit22["weight"]>0 and covered(validation)>=24 and
            val22["brier"]<val21["brier"] and val22["log_loss"]<val21["log_loss"]
            and val22["accuracy"]>=val21["accuracy"])
        raw22=score22(final)
        result["v22_nwp"]={
            "fit":fit22,"selected":fit22["family"] if accepted22 else "V21",
            "validation_v21":val21,"validation_nwp":val22,
            "raw_final":raw22,"selected_final":raw22 if accepted22 else chosen21,
            "train_available":covered(train),"validation_available":covered(validation),
            "final_available":covered(final),
            "coverage_by_model":{m:sum(m in p.get("v22_deltas",{}) for _,p in final)
                                 for m in ("HRRR","NBM")},
            "eligible_for_live_promotion":False,"real_orders_enabled":False}
    result.update(status="RESEARCH_SCORED",train_hours=len(train),validation_hours=len(validation),
        final_start=final[0][0]["target_utc"],fitted_weight=fitted,selected_weight=selected,
        incumbent=old,fixed_v19=fixed,selected_blend=blend,
        verdict="BLEND_IMPROVED" if blend["brier"]<old["brier"] and blend["log_loss"]<old["log_loss"]
            and blend["accuracy"]>=old["accuracy"] else "NO_CLEAR_IMPROVEMENT",
        final_configuration_counts=dict(Counter(r["source_config_version"] for r,_ in final)))
    return result


class Archive:
    def __init__(self,client,cache,interval,*,cache_only=False):
        self.client=client;self.cache=cache;self.interval=max(1.1,interval)
        self.cache_only=cache_only
        self.last=0.;self.sources=[]
        cache.mkdir(parents=True,exist_ok=True)

    def get(self,url,params):
        key=hashlib.sha256(json.dumps([url,params],sort_keys=True).encode()).hexdigest()
        file=self.cache/(key+".raw")
        if file.is_file():
            raw=file.read_bytes()
            cached=True
        else:
            if self.cache_only:
                raise ValueError("FAST_STATION_CACHE_MISS")
            time.sleep(max(0.,self.interval-(time.monotonic()-self.last)))
            self.last=time.monotonic()
            response=self.client.get(url,params=params)
            response.raise_for_status()
            raw=response.content
            if not raw or len(raw)>MAX_BYTES:
                raise ValueError("ARCHIVE_RESPONSE_SIZE")
            # Cache only successful non-HTML payloads; invalid schema is
            # rejected below, and the user may clear this research cache.
            if raw.lstrip().startswith(b"<"):
                raise ValueError("ARCHIVE_HTML_RESPONSE")
            temp=file.with_suffix(".tmp");temp.write_bytes(raw);temp.replace(file)
            cached=False
        if not raw or len(raw)>MAX_BYTES:
            raise ValueError("ARCHIVE_RESPONSE_SIZE")
        self.sources.append(dict(url=url,params=params,sha256=hashlib.sha256(raw).hexdigest(),cached=cached))
        return raw.decode("utf-8-sig")


class FastReplayClient:
    """Prevent a cache miss from triggering a bulk historical index download."""
    def __init__(self,client):
        self.client=client
        self.deadline=time.monotonic()+180.
    def get(self,url,**kwargs):
        if url in {f"{API}/live_data/weather/{city}" for city in CITIES}:
            raise ValueError("FAST_INDEX_CACHE_MISS")
        remaining=self.deadline-time.monotonic()
        if remaining<=0:
            raise ValueError("FAST_MARKET_METADATA_TIME_BUDGET_EXHAUSTED")
        kwargs["timeout"]=min(15.,remaining)
        return self.client.get(url,**kwargs)


def run(client,*,cities,start,end,leads,cache_dir,interval=2.,index_cache_dir=None,
        nwp=False,nwp_max_fields=0,fast=False,offline=False,walkforward_audit=False,decision_only=False,model_lab=False,state_space=False,atmosphere=False,fetch_atmosphere=False,expand_history=False):
    if expand_history and not state_space:raise ValueError('EXPANDED_HISTORY_REQUIRES_STATE_SPACE')
    if (atmosphere and not model_lab) or (fetch_atmosphere and not atmosphere):raise ValueError('ATMOSPHERE_REQUIRES_EXPLICIT_MODEL_LAB')
    if state_space and not model_lab:raise ValueError('STATE_SPACE_REQUIRES_MODEL_LAB')
    decision_only=decision_only or model_lab
    walkforward_audit=walkforward_audit or decision_only
    offline=offline or walkforward_audit
    fast=fast or offline
    if fast and nwp:
        raise ValueError("FAST_MODE_DISALLOWS_NWP_DOWNLOAD")
    identity=dict(start=start.isoformat(),end=end.isoformat(),cities=list(cities),leads=list(leads),
                  feature_version="V23_ASOS_LAMP_V1")
    pair_path=cache_dir/"fast_pairs_v23"/(hashlib.sha256(fast_canonical(identity).encode()).hexdigest()+".json")
    if fast and pair_path.is_file():
        payload=read_pairs(pair_path,identity)
        report=payload["metadata"]
        print("V23: loaded frozen historical features; no network requests.",flush=True)
        scorer=score_group
        if walkforward_audit:
            import inspect
            import sys
            import numpy as np
            from .hourly_score_cache import CachedScorer, digest
            # Fingerprint the scorer and its upstream model code, not the
            # report formatter or future independent research challengers.
            modules=("hourly_v19","hourly_physics","hourly_ensemble_challenger",
                "hourly_v20_regime","hourly_v21_tendency","hourly_v22_nwp",
                "hourly_v23_fast","hourly_v24_residual","hourly_v25_distribution",
                "hourly_v26_pooled","hourly_v27_nonlinear","hourly_v28_direct",
                "hourly_v30_coverage","hourly_score_cache")
            root=Path(__file__).parent
            revision=digest(dict(python=sys.version,numpy=np.__version__,
                functions=[inspect.getsource(fn) for fn in (score_group,mixture,probability)],
                modules={name:hashlib.sha256((root/(name+".py")).read_bytes()).hexdigest()
                         for name in modules}))
            scorer=CachedScorer(cache_dir/"score_cache_v41",revision,score_group,
                                progress=lambda message:print(message,flush=True))
        if decision_only:
            history=None;state_source=None;atmospheric_history=None;atmospheric_source=None;official_membership=None
            if state_space:
                from .hourly_v35_archive_baseline import read_city_points
                from .hourly_v54_state import History
                raw_points={};state_errors={};coverage_by_city={};timelines={}
                from .hourly_expanded_history import coverage, read_verified_calibrations, Membership
                index_root=index_cache_dir or Path("data/weather/historical_archive_cache_v14")
                for city in cities:
                    try:
                        starts=[utc(r["asof"]) for group in payload["groups"] if group["meta"]["city"]==city for r,_ in group["pairs"]]
                        if not starts and not expand_history:raise ValueError("NO_MATCHED_CITY_ROWS")
                        floor=start if expand_history else max(start,min(starts)-timedelta(hours=2))
                        points=read_city_points(city,report,index_root,cache_dir/"station",end,start=floor)
                        if expand_history:
                            lo,hi=int(start.timestamp()*1000),int(end.timestamp()*1000)
                            points=[p for p in points if lo<=p['event_ms']<hi]
                            if atmosphere:timelines[city]=read_verified_calibrations(city,report,cache_dir/"station")
                        coverage_by_city[city]=coverage(points,start,end)
                        if not points:raise ValueError("NO_CACHED_CITY_MINUTES")
                        History({city:points})
                        raw_points[city]=points
                    except (OSError,ValueError,KeyError,TypeError,StopIteration) as exc:
                        state_errors[city]=str(exc)[:200]
                if expand_history and state_errors:raise ValueError('EXPANDED_HISTORY_SOURCE_INCOMPLETE: '+str(state_errors))
                if expand_history and atmosphere:official_membership=Membership(timelines)
                history=History(raw_points)
                state_source=dict(cached_minutes={c:len(p) for c,p in raw_points.items()},
                                  errors=state_errors,receipt_assumption="HISTORICAL_EVENT_PLUS_10_MINUTES_UNVERIFIED",
                                  expanded_history=expand_history,coverage=coverage_by_city)
                print("V54 offline source:",state_source,flush=True)
            if atmosphere:
                from .hourly_v55_atmosphere import FIELDS, History as AtmosphericHistory, parse
                import re
                from collections import defaultdict
                matched=[(r,p) for g in payload["groups"] for r,p in g["pairs"]]
                stations=sorted({s[:-2] for _,p in matched for s in p.get("station_predictions_f",{}) if re.fullmatch(r'K[A-Z0-9]{3}1M',s)})
                if official_membership is not None:stations=sorted({s[:-2] for s in official_membership.station_ids})
                if not matched or not stations:raise ValueError("NO_ATMOSPHERE_STATIONS")
                reader=Archive(client,cache_dir/"atmosphere_v55",interval,cache_only=not fetch_atmosphere)
                first=((start if expand_history else min(utc(r["asof"]) for r,_ in matched))-timedelta(hours=4)).date()
                stop=(end if expand_history else max(utc(r["asof"]) for r,_ in matched)).date()+timedelta(days=1)
                merged=defaultdict(dict);conflicts=set();errors=[]
                cursor=first
                while cursor<stop:
                    last=min(cursor+timedelta(days=14),stop)
                    params=[("station",s[1:]) for s in stations]+[("data",field) for field in FIELDS]+[
                        ("year1",str(cursor.year)),("month1",str(cursor.month)),("day1",str(cursor.day)),
                        ("year2",str(last.year)),("month2",str(last.month)),("day2",str(last.day)),
                        ("tz","Etc/UTC"),("format","onlycomma"),("latlon","no"),("elev","no"),
                        ("missing","M"),("trace","T"),("direct","no"),("report_type","1"),("report_type","3"),("report_type","4")]
                    print(f"V55 atmospheric archive {cursor} to {last} (exclusive date bound)",flush=True)
                    try:
                        parsed=parse(reader.get(IEM+"/asos.py",params),set(stations))
                        for station,seq in parsed.items():
                            for t,v in seq:
                                if not cursor<=t.date()<last:continue
                                if t in merged[station] and merged[station][t]!=v:conflicts.add((station,t))
                                merged[station][t]=v
                    except (httpx.HTTPError,ValueError,KeyError,TypeError,OSError) as exc:
                        errors.append(dict(start=str(cursor),end=str(last),error=str(exc)[:200]))
                    cursor=last
                for station,t in conflicts:merged[station].pop(t,None)
                rows={s:sorted(v.items()) for s,v in merged.items() if v}
                if not rows or errors:raise ValueError("ATMOSPHERE_ARCHIVE_INCOMPLETE: "+str(errors)+"; use --fetch-atmosphere for missing caches")
                atmospheric_history=AtmosphericHistory(rows)
                atmospheric_source=dict(stations={s:len(v) for s,v in rows.items()},requested_stations=stations,
                    sources=reader.sources,receipt_assumption="HISTORICAL_EVENT_PLUS_10_MINUTES_UNVERIFIED",
                    start_date=first.isoformat(),end_date_exclusive=stop.isoformat(),
                    official_membership=official_membership is not None)
                print("V55 atmospheric rows:",atmospheric_source["stations"],flush=True)
            audit=walkforward(payload["groups"],scorer,full_coverage=True,selective=True,lab=model_lab,
                progress=lambda message:print(message,flush=True),state_history=history,atmosphere_history=atmospheric_history,official_membership=official_membership)
            if atmospheric_source is not None:audit["v55_source"]=atmospheric_source
            if state_source is not None:audit["v54_source"]=state_source
            return dict(status=audit["v42_selective"]["status"],pair_cache="HIT",
                source_errors=report.get("source_errors",{}),
                matched_hours=sum(len(g["pairs"]) for g in payload["groups"]),
                v29_walkforward=audit,eligible_for_live_promotion=False,real_orders_enabled=False)
        pool=training_pool(payload["groups"])
        report["groups"]=[dict(**group["meta"],**scorer(group["pairs"],pool=pool,
                            city=group["meta"]["city"],lead=group["meta"]["lead_minutes"]))
                          for group in payload["groups"]]
        report["v27_settlement_balanced"]=balanced_metrics([
            row for g in report["groups"] for row in
            g.get("v27_nonlinear",{}).get("paired_settlement_rows",[])])
        report["v28_settlement_balanced"]=balanced_metrics([
            row for g in report["groups"] for row in
            g.get("v28_direct",{}).get("paired_settlement_rows",[])])
        if walkforward_audit:
            report["v29_walkforward"]=walkforward(payload["groups"],scorer,full_coverage=True,analogue=True,boosted=True,
                progress=lambda message:print(message,flush=True))
        report["pair_cache"]="HIT"
        report["matched_hours"]=sum(g["matched_hours"] for g in report["groups"])
        report["status"]=("RESEARCH_SCORED" if any(g["status"]=="RESEARCH_SCORED" for g in report["groups"])
            else "DESCRIPTIVE_ONLY" if report["matched_hours"] else "NO_ELIGIBLE_STATION_PAIRS")
        return report
    if offline:
        raise ValueError("OFFLINE_FEATURE_CACHE_MISS: "+str(pair_path))
    if fast:
        print("V23: building feature cache from existing archives; no new station or grid downloads.",flush=True)
    archive=Archive(client,cache_dir/"station",interval,cache_only=fast)
    oof={}
    if fast:
        replay_client=FastReplayClient(client)
        baseline={"groups":[],"receipt_assumption":"EVENT_TIME_PLUS_10_MINUTES_UNVERIFIED"}
        for city in cities:
            city_id=dict(start=start.isoformat(),end=end.isoformat(),city=city,
                         leads=list(leads),baseline="RECONSTRUCTED_V14_ARCHIVE_V1")
            city_path=cache_dir/"fast_baseline_v23"/(hashlib.sha256(
                fast_canonical(city_id).encode()).hexdigest()+".json")
            if city_path.is_file():
                saved=read_pairs(city_path,city_id)
                baseline["groups"].extend(saved["groups"])
                for item in saved["rows"]:
                    oof[(city,item["lead"])]=item["rows"]
                print(f"V23: {city} baseline cache hit.",flush=True)
                continue
            print(f"V23: reconstructing {city} historical baseline.",flush=True)
            city_rows={}
            city_report=run_market_backtest(replay_client,cities=(city,),start=start,end=end,leads=leads,
                challenger="v14",cache_dir=index_cache_dir or cache_dir/"index",
                request_interval_seconds=interval,archive_ensemble_rows=city_rows)
            baseline["groups"].extend(city_report["groups"])
            oof.update(city_rows)
            if len(city_report["groups"])==len(leads) and not any(
                    g.get("status") in ("HISTORICAL_SOURCE_UNAVAILABLE","HISTORICAL_MARKET_REPLAY_INVALID")
                    for g in city_report["groups"]):
                write_pairs(city_path,city_id,dict(groups=city_report["groups"],
                    rows=[dict(lead=lead,rows=rows) for (_,lead),rows in city_rows.items()]))
    else:
        baseline=run_market_backtest(client,cities=cities,start=start,end=end,leads=leads,
            challenger="v14",cache_dir=index_cache_dir or cache_dir/"index",
            request_interval_seconds=interval,archive_ensemble_rows=oof)
    timelines={};errors={}
    if fast:
        for group in baseline["groups"]:
            if group.get("status") in ("HISTORICAL_SOURCE_UNAVAILABLE","HISTORICAL_MARKET_REPLAY_INVALID"):
                errors["BASELINE:"+group["city"]+":"+str(group["lead_minutes"])]=group.get("reason",group["status"])
    for city in cities:
        try:
            # Fetch current public history (not current weather); effective
            # and published timestamps are checked per replay cutoff.
            timelines[city]=parse_calibrations(json.loads(archive.get(
                f"{API}/live_data/weather/{city}/calibrations",{})),city)
        except (httpx.HTTPError,ValueError,KeyError,TypeError,OSError) as exc:
            errors[city]=str(exc)[:200]
    configs={(city,r["source_config_version"]) for (city,lead),rows in oof.items() for r in rows}
    stations=sorted({s["station_id"][:-2] for city,tl in timelines.items() for c in tl
                     if (city,c["version"]) in configs for s in c["stations"]})
    mos={};obs={}
    first=start-timedelta(hours=12)
    if stations:
        # The IEM bulk MOS API supports one station per request.
        for station in stations:
            try:
                raw=archive.get(IEM+"/mos.py",dict(station=station,model="LAV",
                    sts=first.isoformat(),ets=end.isoformat(),format="csv"))
                mos[station]=parse_mos(raw,station)
            except (httpx.HTTPError,ValueError,KeyError,TypeError,OSError) as exc:
                errors["LAMP:"+station]=str(exc)[:200]
        # One batched ASOS request; three-letter US network IDs.
        try:
            stop=end.date()+timedelta(days=1)
            params=[("station",s[1:]) for s in stations]+[
                ("data","tmpf"),("year1",str(first.year)),("month1",str(first.month)),
                ("day1",str(first.day)),("year2",str(stop.year)),("month2",str(stop.month)),
                ("day2",str(stop.day)),("tz","Etc/UTC"),("format","onlycomma"),
                ("latlon","no"),("elev","no"),("missing","M"),("trace","T"),("direct","no"),
                ("report_type","1"),("report_type","3"),("report_type","4")]
            try:
                obs=parse_asos(archive.get(IEM+"/asos.py",params),set(stations))
            except ValueError as exc:
                if not fast or str(exc)!="FAST_STATION_CACHE_MISS":
                    raise
                raw, allowed, original=recover_asos(archive.cache,IEM+"/asos.py",params)
                recovered=parse_asos(raw.decode("utf-8-sig"),allowed)
                obs={sid:values for sid,values in recovered.items() if sid in stations}
                archive.sources.append(dict(url=IEM+"/asos.py",params=original,
                    sha256=hashlib.sha256(raw).hexdigest(),cached=True,compatible_superset=True))
                print("V23: reused compatible ASOS cache from earlier replay.",flush=True)
        except (httpx.HTTPError,ValueError,KeyError,TypeError,OSError) as exc:
            errors["ASOS"]=str(exc)[:200]
    fields=None
    if nwp and stations:
        coords={}
        try:
            metadata=json.loads(archive.get(AWC,{"ids":",".join(stations),"format":"json"}))
            for city,timeline in timelines.items():
                for config in timeline:
                    if (city,config["version"]) not in configs:
                        continue
                    try:
                        coords.update(parse_station_coordinates(metadata,[config]))
                    except (ValueError,KeyError,TypeError) as exc:
                        errors["NWP_COORDS:"+city+":"+config["version"]]=str(exc)[:200]
        except (httpx.HTTPError,ValueError,KeyError,TypeError,OSError) as exc:
            errors["NWP_COORDS"]=str(exc)[:200]
        fields=FieldArchive(client,cache_dir/"nwp_samples_v22",coords,nwp_max_fields)
    report=dict(status="NO_ELIGIBLE_STATION_PAIRS",mode="V19_ARCHIVED_LAMP_ASOS_RESEARCH",
        original_publication_times_verified=False,real_orders_enabled=False,
        eligible_for_live_promotion=False,mos_delay_minutes=90,asos_delay_minutes=10,
        index_delay_assumption=baseline.get("receipt_assumption"),
        baseline_identity="RECONSTRUCTED_V14",groups=[],source_errors=errors,
        sources=archive.sources,station_counts={s:dict(lamp_targets=len(mos.get(s,{})),
                asos_observations=len(obs.get(s,[]))) for s in stations})
    pair_groups=[]
    for city in cities:
        for lead in leads:
            rows=oof.get((city,lead),[])
            pairs=[];reasons=Counter()
            for row in rows:
                try:
                    e=make_evidence(row,timelines.get(city,[]),mos,obs)
                    p=station_prediction(e)
                    # Same already-available LAMP run, exact historical index
                    # observation time, never the target's observed temperature.
                    anchor=utc(row["index_event_utc"])
                    if anchor>utc(row["asof"]):
                        raise ValueError("FUTURE_INDEX_EVENT")
                    weights,_,_=config_members(e["config"])
                    p["v21_delta_f"]=tendency(mos,weights,
                        utc(e["fields"]["LAMP"]["run"]),
                        utc(row["target_utc"]),anchor)
                    if fast:
                        p["v23_obs_delta_f"]=observed_delta(e,weights,anchor)
                    if nwp:
                        p["v22_deltas"]={}
                        if fields is not None and set(weights)<=set(fields.coords):
                            for model in ("HRRR","NBM"):
                                delta=nwp_delta(fields.read,model,utc(row["target_utc"]),
                                                anchor,utc(row["asof"]),weights)
                                if delta is not None:
                                    p["v22_deltas"][model]=delta
                    pairs.append((row,p))
                except (ValueError,KeyError,TypeError,OverflowError) as exc:
                    reasons[str(exc)]+=1
            group=score_group(pairs)
            meta=dict(city=city,lead_minutes=lead,baseline_hours=len(rows),unavailable=dict(reasons))
            report["groups"].append(dict(**meta,**group))
            if fast:
                pair_groups.append(dict(meta=meta,pairs=pairs))
    if nwp:
        report["v22_archive"]={
            "status":"AVAILABLE" if fields and fields.sources else "NO_ARCHIVED_FIELDS",
            "assumed_publication_delay_minutes":120,"fixed_cycle_hours_before_target":3,
            "coordinates":"CURRENT_AWC_ICAO_PROXY_NOT_HISTORICAL_SENSOR_COORDINATES",
            "stats":dict(fields.stats) if fields else {},
            "errors":dict(fields.errors) if fields else {},
            "error_examples":fields.error_examples if fields else [],
            "fields":fields.sources if fields else [],
            "max_new_field_attempts":nwp_max_fields,
            "original_publication_times_verified":False,
            "eligible_for_live_promotion":False,"real_orders_enabled":False}
    if fast:
        report["pair_cache"]="NOT_WRITTEN"
        report["baseline_source_groups"]=[{k:g[k] for k in ("city","lead_minutes","status","reason","source_index","source_markets") if k in g}
                                         for g in baseline["groups"]]
        if not errors and any(g["pairs"] for g in pair_groups) and not any(
                g.get("status") in ("HISTORICAL_SOURCE_UNAVAILABLE","HISTORICAL_MARKET_REPLAY_INVALID")
                for g in baseline["groups"]):
            write_pairs(pair_path,identity,dict(metadata={k:v for k,v in report.items() if k!="groups"},
                                                groups=pair_groups))
            report["pair_cache"]="CREATED"
            print("V23: reusable historical feature cache saved.",flush=True)
    report["matched_hours"]=sum(g["matched_hours"] for g in report["groups"])
    report["status"]=("RESEARCH_SCORED" if any(g["status"]=="RESEARCH_SCORED" for g in report["groups"])
        else "DESCRIPTIVE_ONLY" if report["matched_hours"] else "NO_ELIGIBLE_STATION_PAIRS")
    if fast and errors:
        report["status"]="FAST_REPLAY_INCOMPLETE"
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--days",type=int,default=90)
    p.add_argument("--end-utc",required=True)
    p.add_argument("--city",action="append",choices=tuple(CITIES))
    p.add_argument("--lead",action="append",type=int,choices=LEAD_MINUTES)
    p.add_argument("--cache-dir",type=Path,default=Path("data/weather/v19_archive_cache"))
    p.add_argument("--index-cache-dir",type=Path,default=None)
    p.add_argument("--request-interval-seconds",type=float,default=2.)
    p.add_argument("--fast",action="store_true",help="Fast historical replay using cached station data; no NWP downloads")
    p.add_argument("--offline",action="store_true",help="Require an existing frozen feature cache; no network or reconstruction")
    p.add_argument("--walkforward",action="store_true",help="V29: three chronological offline audit windows")
    p.add_argument("--decision-only",action="store_true",help="V42: cached V30/consensus decision audit only; skip legacy reports and V40/V41")
    p.add_argument("--model-lab",action="store_true",help="V43: evaluate both new residual models with cached V30 folds")
    p.add_argument("--state-space",action="store_true",help="V54: offline full minute-index state estimator (requires --model-lab)")
    p.add_argument("--atmosphere",action="store_true",help="V55: historical atmospheric features; cache only by default")
    p.add_argument("--fetch-atmosphere",action="store_true",help="Explicitly allow new IEM atmospheric archive requests")
    p.add_argument("--expand-history",action="store_true",help="Research only: use full requested cached minute-index range and published historical station membership (requires --state-space)")
    p.add_argument("--nwp",action="store_true",help="Download historical HRRR/NBM fields for V22")
    p.add_argument("--nwp-max-fields",type=int,default=0,help="Maximum new field attempts; zero means unlimited")
    p.add_argument("--output",type=Path,default=Path("data/weather/v19-historical.json"))
    a=p.parse_args()
    if a.state_space and not a.model_lab:p.error('--state-space requires --model-lab')
    if a.expand_history and not a.state_space:p.error('--expand-history requires --state-space')
    if (a.atmosphere and not a.model_lab) or (a.fetch_atmosphere and not a.atmosphere):p.error('--atmosphere requires --model-lab; --fetch-atmosphere requires --atmosphere')
    a.decision_only=a.decision_only or a.model_lab
    a.offline=a.offline or a.walkforward or a.decision_only
    a.fast=a.fast or a.offline
    if a.fast and a.nwp:
        p.error("--fast cannot be combined with --nwp")
    if not 1<=a.days<=90 or a.request_interval_seconds<0 or a.nwp_max_fields<0:
        p.error("days must be 1..90; interval must be nonnegative")
    end=utc(a.end_utc);start=end-timedelta(days=a.days)
    if end>datetime.now(UTC):
        p.error("historical end must not be in the future")
    with httpx.Client(timeout=90,follow_redirects=False,
                      headers={"User-Agent":"KalshiEdge-V19-Historical-Research/1.0"}) as client:
        result=run(client,cities=tuple(dict.fromkeys(a.city or CITIES)),
            start=start,end=end,leads=tuple(dict.fromkeys(a.lead or LEAD_MINUTES)),
            cache_dir=a.cache_dir,interval=a.request_interval_seconds,index_cache_dir=a.index_cache_dir,
            nwp=a.nwp,nwp_max_fields=a.nwp_max_fields,fast=a.fast,offline=a.offline,
            walkforward_audit=a.walkforward,decision_only=a.decision_only,model_lab=a.model_lab,state_space=a.state_space,atmosphere=a.atmosphere,fetch_atmosphere=a.fetch_atmosphere,expand_history=a.expand_history)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    if a.model_lab:
        v=result["v29_walkforward"]["v43_lab"]
        print("V43 fast residual model lab | "+v["metrics"]["status"])
        print("Selected fold/groups:",v["selected_groups"],"| applied pairs:",v["applied_pairs"])
        print("Model    Accuracy  Brier     Balanced Acc  Balanced Brier  LogLoss")
        for name in ("V24","V30","V43A","V43B","V43"):
            m=v["metrics"]["models"].get(name)
            if m:
                print(f'{name:<8} {m["accuracy"]:>8.4f}  {m["brier"]:>8.4f}  '
                      f'{m["balanced_accuracy"]:>12.4f} {m["balanced_brier"]:>14.4f} {m["log_loss"]:>8.4f}')
        for name,thresholds in v["single_decision"]["models"].items():
            m=thresholds["0.90"]
            fmt=lambda x:f"{x:.4f}" if x is not None else "N/A"
            print(f'90% single-decision {name}: {m["correct"]}/{m["decisions"]} correct; '
                  f'accuracy {fmt(m["accuracy"])}; coverage {fmt(m["coverage"])}')
        print("Feature cache:",result["pair_cache"])
        print("Source errors:",result["source_errors"])
        v=result["v29_walkforward"]["v44_temporal"]
        print("V44 causal recent-error model lab | "+v["metrics"]["status"])
        print("Selected fold/groups:",v["selected_groups"],"| applied pairs:",v["applied_pairs"])
        print("Model    Accuracy  Brier     Balanced Acc  Balanced Brier  LogLoss")
        for name in ("V24","V30","V44A","V44B","V44"):
            m=v["metrics"]["models"].get(name)
            if m:
                print(f'{name:<8} {m["accuracy"]:>8.4f}  {m["brier"]:>8.4f}  '
                      f'{m["balanced_accuracy"]:>12.4f} {m["balanced_brier"]:>14.4f} {m["log_loss"]:>8.4f}')
        for name,thresholds in v["single_decision"]["models"].items():
            m=thresholds["0.90"]
            fmt=lambda x:f"{x:.4f}" if x is not None else "N/A"
            print(f'90% single-decision {name}: {m["correct"]}/{m["decisions"]} correct; '
                  f'accuracy {fmt(m["accuracy"])}; coverage {fmt(m["coverage"])}')
        v=result["v29_walkforward"]["v45_pooled_temporal"]
        print("V45 pooled recent-error model lab | "+v["metrics"]["status"])
        print("Selected fold/groups:",v["selected_groups"],"| applied pairs:",v["applied_pairs"])
        print("Model    Accuracy  Brier     Balanced Acc  Balanced Brier  LogLoss")
        for name in ("V24","V30","V45A","V45B","V45"):
            m=v["metrics"]["models"].get(name)
            if m:
                print(f'{name:<8} {m["accuracy"]:>8.4f}  {m["brier"]:>8.4f}  '
                      f'{m["balanced_accuracy"]:>12.4f} {m["balanced_brier"]:>14.4f} {m["log_loss"]:>8.4f}')
        for name,thresholds in v["single_decision"]["models"].items():
            m=thresholds["0.90"]
            fmt=lambda x:f"{x:.4f}" if x is not None else "N/A"
            print(f'90% single-decision {name}: {m["correct"]}/{m["decisions"]} correct; '
                  f'accuracy {fmt(m["accuracy"])}; coverage {fmt(m["coverage"])}')
        v=result["v29_walkforward"]["v46_ensemble"]
        print("V46 constrained temperature ensemble | "+v["metrics"]["status"])
        print("Selected fold/groups:",v["selected_groups"],"| applied pairs:",v["applied_pairs"])
        print("Model    Accuracy  Brier     Balanced Acc  Balanced Brier  LogLoss")
        for name in ("V24","V30","V46A","V46B","V46"):
            m=v["metrics"]["models"].get(name)
            if m:
                print(f'{name:<8} {m["accuracy"]:>8.4f}  {m["brier"]:>8.4f}  '
                      f'{m["balanced_accuracy"]:>12.4f} {m["balanced_brier"]:>14.4f} {m["log_loss"]:>8.4f}')
        for name,thresholds in v["single_decision"]["models"].items():
            m=thresholds["0.90"]
            fmt=lambda x:f"{x:.4f}" if x is not None else "N/A"
            print(f'90% single-decision {name}: {m["correct"]}/{m["decisions"]} correct; '
                  f'accuracy {fmt(m["accuracy"])}; coverage {fmt(m["coverage"])}')
        v=result["v29_walkforward"]["v47_trajectory"]
        print("V47 causal index trajectory | "+v["metrics"]["status"])
        print("Selected fold/groups:",v["selected_groups"],"| applied pairs:",v["applied_pairs"])
        print("Model    Accuracy  Brier     Balanced Acc  Balanced Brier  LogLoss")
        for name in ("V24","V30","V47A","V47B","V47"):
            m=v["metrics"]["models"].get(name)
            if m:
                print(f'{name:<8} {m["accuracy"]:>8.4f}  {m["brier"]:>8.4f}  '
                      f'{m["balanced_accuracy"]:>12.4f} {m["balanced_brier"]:>14.4f} {m["log_loss"]:>8.4f}')
        for name,thresholds in v["single_decision"]["models"].items():
            m=thresholds["0.90"]
            fmt=lambda x:f"{x:.4f}" if x is not None else "N/A"
            print(f'90% single-decision {name}: {m["correct"]}/{m["decisions"]} correct; '
                  f'accuracy {fmt(m["accuracy"])}; coverage {fmt(m["coverage"])}')
        v=result["v29_walkforward"]["v48_spatial"]
        print("V48 station spatial model | "+v["metrics"]["status"])
        print("Selected fold/groups:",v["selected_groups"],"| applied pairs:",v["applied_pairs"])
        print("Model    Accuracy  Brier     Balanced Acc  Balanced Brier  LogLoss")
        for name in ("V24","V30","V48A","V48B","V48"):
            m=v["metrics"]["models"].get(name)
            if m:
                print(f'{name:<8} {m["accuracy"]:>8.4f}  {m["brier"]:>8.4f}  '
                      f'{m["balanced_accuracy"]:>12.4f} {m["balanced_brier"]:>14.4f} {m["log_loss"]:>8.4f}')
        for name,thresholds in v["single_decision"]["models"].items():
            m=thresholds["0.90"]
            fmt=lambda x:f"{x:.4f}" if x is not None else "N/A"
            print(f'90% single-decision {name}: {m["correct"]}/{m["decisions"]} correct; '
                  f'accuracy {fmt(m["accuracy"])}; coverage {fmt(m["coverage"])}')
        v=result["v29_walkforward"]["v49_errors"]
        print(f'V49 paired error audit | {v["pairs"]} pairs, {v["city_hours"]} city-hours')
        print("Model    Rescued  Harmed  Balanced Brier Delta   Descriptive 95% day-block interval")
        for name,m in v["models"].items():
            p=m["paired"]; ci=p["day_block_brier_delta"];d=p["balanced_brier_delta"]
            fmt=lambda x:f"{x:+.6f}" if x is not None else "N/A"
            bounds=" to ".join(fmt(x) for x in ci["interval"]) if ci["interval"] is not None else "INSUFFICIENT_BLOCKS"
            print(f'{name:<8} {p["rescued"]:>7} {p["harmed"]:>7} {fmt(d):>20}   {bounds} ({ci["blocks"]} days)')
        print("V30 high-confidence mistakes:")
        for m in v["models"]["V30"]["mistakes"]:
            print(f'{m["city"]} {m["lead_minutes"]}m {m["target_utc"]} | '
                  f'current={m["current"]:.2f} strike={m["strike"]:.2f} actual={m["actual"]:.2f} P(YES)={m["probability_yes"]:.4f}')
        print("V30 city/horizon weaknesses (all groups, highest Brier first):")
        for m in sorted(v["models"]["V30"]["groups"],key=lambda x:-x["brier"]):
            print(f'{m["city"]:<12} {m["lead_minutes"]:>2}m | n={m["pairs"]:>3} incorrect={m["incorrect"]:>3} Brier={m["brier"]:.4f} accuracy={m["accuracy"]:.4f}')
        v=result["v29_walkforward"]["v50_calibration"]
        print("V50 validation-fitted probability calibration | "+v["metrics"]["status"])
        print("Applied pairs:",v["applied_pairs"])
        for i,params in enumerate(v["parameters_by_fold"],1):
            print(f'Fold {i}: {params}')
        print("Model    Accuracy  Brier     Balanced Acc  Balanced Brier  LogLoss")
        for name in ("V24","V30","V50A","V50"):
            m=v["metrics"]["models"].get(name)
            if m:
                print(f'{name:<8} {m["accuracy"]:>8.4f}  {m["brier"]:>8.4f}  '
                      f'{m["balanced_accuracy"]:>12.4f} {m["balanced_brier"]:>14.4f} {m["log_loss"]:>8.4f}')
        for name,thresholds in v["single_decision"]["models"].items():
            m=thresholds["0.90"]
            fmt=lambda x:f"{x:.4f}" if x is not None else "N/A"
            print(f'90% single-decision {name}: {m["correct"]}/{m["decisions"]} correct; '
                  f'accuracy {fmt(m["accuracy"])}; coverage {fmt(m["coverage"])}')
        v=result["v29_walkforward"]["v51_risk_policy"]
        print("V51 chronological confidence-policy comparison")
        for i,fold in enumerate(v["folds"],1):
            print(f'Fold {i}: {fold["selected"]} | calibration city-hours={fold["calibration_city_hours"]} | selection V30={fold["validation"]["V30"]} V51={fold["validation"]["V51"]}')
        for name,m in v["metrics"].items():
            fmt=lambda x:f"{x:.4f}" if x is not None else "N/A"
            print(f'{name}: {m["correct"]}/{m["decisions"]} correct; incorrect {m["incorrect"]}; accuracy {fmt(m["accuracy"])}; coverage {fmt(m["coverage"])}')
        v=result["v29_walkforward"]["v52_stack"]
        print("V52 split-validation residual/calibration stack | "+v["metrics"]["status"])
        print("Applied pairs:",v["applied_pairs"])
        for i,selection in enumerate(v["selections"],1):
            print(f'Fold {i}: {selection}')
        print("Model    Accuracy  Brier     Balanced Acc  Balanced Brier  LogLoss")
        for name in ("V24","V30","V52A","V52"):
            m=v["metrics"]["models"].get(name)
            if m:
                print(f'{name:<8} {m["accuracy"]:>8.4f}  {m["brier"]:>8.4f}  '
                      f'{m["balanced_accuracy"]:>12.4f} {m["balanced_brier"]:>14.4f} {m["log_loss"]:>8.4f}')
        for name,thresholds in v["single_decision"]["models"].items():
            m=thresholds["0.90"]
            fmt=lambda x:f"{x:.4f}" if x is not None else "N/A"
            print(f'90% single-decision {name}: {m["correct"]}/{m["decisions"]} correct; '
                  f'accuracy {fmt(m["accuracy"])}; coverage {fmt(m["coverage"])}')
        if a.state_space:
            v=result["v29_walkforward"]["v54_state"]
            print("V54 minute-index state-space | "+v["metrics"]["status"])
            print("Source:",result["v29_walkforward"]["v54_source"])
            print("Selected fold/groups:",v["selected_groups"],"| applied pairs:",v["applied_pairs"])
            print("Model    Accuracy  Brier     Balanced Acc  Balanced Brier  LogLoss")
            for name in ("V24","V30","V54A","V54B","V54"):
                m=v["metrics"]["models"].get(name)
                if m:
                    print(f'{name:<8} {m["accuracy"]:>8.4f}  {m["brier"]:>8.4f}  '
                          f'{m["balanced_accuracy"]:>12.4f} {m["balanced_brier"]:>14.4f} {m["log_loss"]:>8.4f}')
            for name,thresholds in v["single_decision"]["models"].items():
                m=thresholds["0.90"]
                fmt=lambda x:f"{x:.4f}" if x is not None else "N/A"
                print(f'90% single-decision {name}: {m["correct"]}/{m["decisions"]} correct; '
                      f'accuracy {fmt(m["accuracy"])}; coverage {fmt(m["coverage"])}')
        if a.atmosphere:
            v=result["v29_walkforward"]["v55_atmosphere"]
            print("V55 atmospheric feature model | "+v["metrics"]["status"])
            print("Training city-hours:",v["training_city_hours"],"| Selected fold/groups:",v["selected_groups"],"| applied pairs:",v["applied_pairs"])
            print("Model    Accuracy  Brier     Balanced Acc  Balanced Brier  LogLoss")
            for name in ("V24","V30","V55"):
                m=v["metrics"]["models"].get(name)
                if m:
                    print(f'{name:<8} {m["accuracy"]:>8.4f}  {m["brier"]:>8.4f}  '
                          f'{m["balanced_accuracy"]:>12.4f} {m["balanced_brier"]:>14.4f} {m["log_loss"]:>8.4f}')
            for name,thresholds in v["single_decision"]["models"].items():
                m=thresholds["0.90"]
                fmt=lambda x:f"{x:.4f}" if x is not None else "N/A"
                print(f'90% single-decision {name}: {m["correct"]}/{m["decisions"]} correct; '
                      f'accuracy {fmt(m["accuracy"])}; coverage {fmt(m["coverage"])}')
        if a.state_space:
            v=result["v29_walkforward"]["v56_dense"]
            print("V56 dense index temperature learning | "+v["metrics"]["status"])
            print("Training examples:",v["training_examples"],"| city-hour clusters:",v["training_city_hour_clusters"])
            print("Selected fold/groups:",v["selected_groups"],"| applied pairs:",v["applied_pairs"])
            print("Model    Accuracy  Brier     Balanced Acc  Balanced Brier  LogLoss")
            for name in ("V24","V30","V56"):
                m=v["metrics"]["models"].get(name)
                if m:
                    print(f'{name:<8} {m["accuracy"]:>8.4f}  {m["brier"]:>8.4f}  '
                          f'{m["balanced_accuracy"]:>12.4f} {m["balanced_brier"]:>14.4f} {m["log_loss"]:>8.4f}')
            for name,thresholds in v["single_decision"]["models"].items():
                m=thresholds["0.90"]
                fmt=lambda x:f"{x:.4f}" if x is not None else "N/A"
                print(f'90% single-decision {name}: {m["correct"]}/{m["decisions"]} correct; '
                      f'accuracy {fmt(m["accuracy"])}; coverage {fmt(m["coverage"])}')
        if a.state_space and a.atmosphere:
            v=result["v29_walkforward"]["v57_combined"]
            print("V57 dense nonlinear atmospheric learning | "+v["metrics"]["status"])
            print("Training examples:",v["training_examples"],"| city-hour clusters:",v["training_city_hour_clusters"])
            print("Selected fold/groups:",v["selected_groups"],"| applied pairs:",v["applied_pairs"])
            print("Model    Accuracy  Brier     Balanced Acc  Balanced Brier  LogLoss")
            for name in ("V24","V30","V57"):
                m=v["metrics"]["models"].get(name)
                if m:
                    print(f'{name:<8} {m["accuracy"]:>8.4f}  {m["brier"]:>8.4f}  '
                          f'{m["balanced_accuracy"]:>12.4f} {m["balanced_brier"]:>14.4f} {m["log_loss"]:>8.4f}')
            for name,thresholds in v["single_decision"]["models"].items():
                m=thresholds["0.90"]
                fmt=lambda x:f"{x:.4f}" if x is not None else "N/A"
                print(f'90% single-decision {name}: {m["correct"]}/{m["decisions"]} correct; '
                      f'accuracy {fmt(m["accuracy"])}; coverage {fmt(m["coverage"])}')
        print("Historical exploratory model comparison; no live certification. JSON:",a.output)
        return
    if a.decision_only:
        v=result["v29_walkforward"]["v42_selective"]
        print("V42 selective decision research | "+v["status"])
        for i,fold in enumerate(v["folds"],1):
            print(f'Fold {i}: {fold["selected"]} ({len(fold["supported_groups"])} supported groups)')
        print("Policy      Decisions  Correct  Incorrect  Accuracy  Coverage")
        for name,m in v["metrics"].items():
            fmt=lambda x:f"{x:.4f}" if x is not None else "N/A"
            print(f'{name:<12} {m["decisions"]:>9} {m["correct"]:>8} {m["incorrect"]:>10} {fmt(m["accuracy"]):>9} {fmt(m["coverage"]):>9}')
        print("Feature cache:",result["pair_cache"])
        print("Source errors:",result["source_errors"])
        print("Historical exploratory decision policy; no live certification. JSON:",a.output)
        return
    print("V19 station historical replay | "+result["status"])
    print("City          Lead   Pairs  Final  V14 Brier  V19 Brier  Blend Brier  V14 Acc  V19 Acc  Blend Acc")
    for g in result["groups"]:
        o,v,b=(g.get(k,{}) for k in ("incumbent","fixed_v19","selected_blend"))
        f=lambda x:f"{x:.4f}" if isinstance(x,(int,float)) else "N/A"
        print(f'{g["city"]:<13} {g["lead_minutes"]:>3}m {g["matched_hours"]:>6} {o.get("hours",0):>6}'
              f' {f(o.get("brier")):>10} {f(v.get("brier")):>10} {f(b.get("brier")):>12}'
              f' {f(o.get("accuracy")):>8} {f(v.get("accuracy")):>8} {f(b.get("accuracy")):>10}')
    print("V20 historical regime research")
    print("City          Lead Final  V19 Brier  V20 Brier  V19 Acc  V20 Acc  Selected")
    total=0; correct_old=correct_new=0.; brier_old=brier_new=0.
    for g in result["groups"]:
        v=g.get("v20_regime")
        if not v:
            continue
        old,new=g["selected_blend"],v["selected_final"]
        n=old["hours"]
        total+=n
        correct_old+=old["accuracy"]*n; correct_new+=new["accuracy"]*n
        brier_old+=old["brier"]*n; brier_new+=new["brier"]*n
        print(f'{g["city"]:<13} {g["lead_minutes"]:>3}m {n:>5}'
              f' {old["brier"]:>10.4f} {new["brier"]:>10.4f}'
              f' {old["accuracy"]:>8.4f} {new["accuracy"]:>8.4f}  {v["selected"]}')
    if total:
        print(f"V20 paired final total: {total}; accuracy {correct_old/total:.6f} -> {correct_new/total:.6f}; "
              f"Brier {brier_old/total:.6f} -> {brier_new/total:.6f}")
    else:
        print("V20: INSUFFICIENT_EVIDENCE")
    print("V21 anchored LAMP tendency research")
    print("City          Lead Final Available  V20 Brier  V21 Brier  V20 Acc  V21 Acc  Selected")
    n21=0; acc20=acc21=bs20=bs21=0.
    for g in result["groups"]:
        t=g.get("v21_tendency")
        if not t:
            continue
        old=g["v20_regime"]["selected_final"]; new=t["selected_final"]
        n=old["hours"];n21+=n
        acc20+=n*old["accuracy"];acc21+=n*new["accuracy"]
        bs20+=n*old["brier"];bs21+=n*new["brier"]
        print(f'{g["city"]:<13} {g["lead_minutes"]:>3}m {n:>5} {t["final_available"]:>9}'
              f' {old["brier"]:>10.4f} {new["brier"]:>10.4f}'
              f' {old["accuracy"]:>8.4f} {new["accuracy"]:>8.4f}  {t["selected"]}')
    if n21:
        print(f"V21 paired final total: {n21}; accuracy {acc20/n21:.6f} -> {acc21/n21:.6f}; "
              f"Brier {bs20/n21:.6f} -> {bs21/n21:.6f}")
    else:
        print("V21: INSUFFICIENT_EVIDENCE")
    if a.nwp:
        print("V22 historical HRRR/NBM tendency research")
        print("City          Lead Final HRRR NBM   V21 Brier  V22 Brier  V21 Acc  V22 Acc  Selected")
        total=0; ao=an=bo=bn=0.
        for g in result["groups"]:
            v=g.get("v22_nwp")
            if not v:
                continue
            old=g["v21_tendency"]["selected_final"];new=v["selected_final"];n=old["hours"]
            total+=n;ao+=n*old["accuracy"];an+=n*new["accuracy"]
            bo+=n*old["brier"];bn+=n*new["brier"]
            counts=v["coverage_by_model"]
            print(f'{g["city"]:<13} {g["lead_minutes"]:>3}m {n:>5} {counts["HRRR"]:>4} {counts["NBM"]:>3}'
                  f' {old["brier"]:>10.4f} {new["brier"]:>10.4f}'
                  f' {old["accuracy"]:>8.4f} {new["accuracy"]:>8.4f}  {v["selected"]}')
        if total:
            print(f"V22 paired final total: {total}; accuracy {ao/total:.6f} -> {an/total:.6f}; "
                  f"Brier {bo/total:.6f} -> {bn/total:.6f}")
        archive=result["v22_archive"]
        print("V22 archive:",archive["status"],json.dumps(archive["stats"]))
        print("V22 field errors:",json.dumps(archive["errors"]))
        print("V22 error examples:",json.dumps(archive["error_examples"][:3]))
    if a.fast:
        print("V23 fast ASOS/LAMP tendency research")
        print("City          Lead Final  V21 Brier  V23 Brier  V21 Acc  V23 Acc  Selected")
        n23=0; ao=an=bo=bn=0.
        for g in result["groups"]:
            v=g.get("v23_fast")
            if not v:
                continue
            old=g["v21_tendency"]["selected_final"];new=v["selected_final"];n=old["hours"]
            n23+=n;ao+=n*old["accuracy"];an+=n*new["accuracy"]
            bo+=n*old["brier"];bn+=n*new["brier"]
            print(f'{g["city"]:<13} {g["lead_minutes"]:>3}m {n:>5}'
                  f' {old["brier"]:>10.4f} {new["brier"]:>10.4f}'
                  f' {old["accuracy"]:>8.4f} {new["accuracy"]:>8.4f}  {v["selected"]}')
        if n23:
            print(f"V23 paired final total: {n23}; accuracy {ao/n23:.6f} -> {an/n23:.6f}; "
                  f"Brier {bo/n23:.6f} -> {bn/n23:.6f}")
        else:
            print("V23: INSUFFICIENT_EVIDENCE")
        print("V24 offline robust residual research")
        print("City          Lead Final  V23 Brier  V24 Brier  V23 Acc  V24 Acc  Selected")
        n24=0; ao=an=bo=bn=0.
        for g in result["groups"]:
            v=g.get("v24_residual")
            if not v:
                continue
            old=g["v23_fast"]["selected_final"];new=v["selected_final"];n=old["hours"]
            n24+=n;ao+=n*old["accuracy"];an+=n*new["accuracy"]
            bo+=n*old["brier"];bn+=n*new["brier"]
            print(f'{g["city"]:<13} {g["lead_minutes"]:>3}m {n:>5}'
                  f' {old["brier"]:>10.4f} {new["brier"]:>10.4f}'
                  f' {old["accuracy"]:>8.4f} {new["accuracy"]:>8.4f}  {v["selected"]}')
        if n24:
            print(f"V24 paired final total: {n24}; accuracy {ao/n24:.6f} -> {an/n24:.6f}; "
                  f"Brier {bo/n24:.6f} -> {bn/n24:.6f}")
        else:
            print("V24: INSUFFICIENT_EVIDENCE")
        print("V25 offline walk-forward error distribution research")
        print("City          Lead Final Errors  V24 Brier  V25 Brier  V24 Acc  V25 Acc  Selected")
        n25=0; ao=an=bo=bn=0.
        for g in result["groups"]:
            v=g.get("v25_distribution")
            if not v:
                continue
            old=g["v24_residual"]["selected_final"];new=v["selected_final"];n=old["hours"]
            n25+=n;ao+=n*old["accuracy"];an+=n*new["accuracy"]
            bo+=n*old["brier"];bn+=n*new["brier"]
            print(f'{g["city"]:<13} {g["lead_minutes"]:>3}m {n:>5} {v["fit"]["n"]:>6}'
                  f' {old["brier"]:>10.4f} {new["brier"]:>10.4f}'
                  f' {old["accuracy"]:>8.4f} {new["accuracy"]:>8.4f}  {v["selected"]}')
        if n25:
            print(f"V25 paired final total: {n25}; accuracy {ao/n25:.6f} -> {an/n25:.6f}; "
                  f"Brier {bo/n25:.6f} -> {bn/n25:.6f}")
        else:
            print("V25: INSUFFICIENT_EVIDENCE")
        print("V26 offline pooled residual research")
        print("City          Lead Final  TrainEvents  V25 Brier  V26 Brier  V25 Acc  V26 Acc  Selected")
        n26=0; ao=an=bo=bn=0.
        for g in result["groups"]:
            v=g.get("v26_pooled")
            if not v:
                continue
            old=g["v25_distribution"]["selected_final"];new=v["selected_final"];n=old["hours"]
            n26+=n;ao+=n*old["accuracy"];an+=n*new["accuracy"]
            bo+=n*old["brier"];bn+=n*new["brier"]
            print(f'{g["city"]:<13} {g["lead_minutes"]:>3}m {n:>5} {v["fit"]["unique_settlements"]:>12}'
                  f' {old["brier"]:>10.4f} {new["brier"]:>10.4f}'
                  f' {old["accuracy"]:>8.4f} {new["accuracy"]:>8.4f}  {v["selected"]}')
        if n26:
            print(f"V26 paired final total: {n26}; accuracy {ao/n26:.6f} -> {an/n26:.6f}; "
                  f"Brier {bo/n26:.6f} -> {bn/n26:.6f}")
        else:
            print("V26: INSUFFICIENT_EVIDENCE_OR_FEATURE_CACHE_NOT_LOADED")
        print("V27 offline nonlinear residual research")
        print("City          Lead Final  V26 Brier  V27 Brier  V26 Acc  V27 Acc  Selected")
        n27=0; ao=an=bo=bn=0.
        for g in result["groups"]:
            v=g.get("v27_nonlinear")
            if not v:
                continue
            old=g["v26_pooled"]["selected_final"];new=v["selected_final"];n=old["hours"]
            n27+=n;ao+=n*old["accuracy"];an+=n*new["accuracy"]
            bo+=n*old["brier"];bn+=n*new["brier"]
            print(f'{g["city"]:<13} {g["lead_minutes"]:>3}m {n:>5}'
                  f' {old["brier"]:>10.4f} {new["brier"]:>10.4f}'
                  f' {old["accuracy"]:>8.4f} {new["accuracy"]:>8.4f}  {v["selected"]}')
        if n27:
            print(f"V27 paired final total: {n27}; accuracy {ao/n27:.6f} -> {an/n27:.6f}; "
                  f"Brier {bo/n27:.6f} -> {bn/n27:.6f}")
        else:
            print("V27: INSUFFICIENT_EVIDENCE_OR_FEATURE_CACHE_NOT_LOADED")
        audit=result.get("v27_settlement_balanced",{})
        if audit.get("status")=="RESEARCH_SCORED":
            print(f'V27 settlement-balanced: {audit["unique_settlements"]} city-hours; '
                  f'accuracy {audit["old"]["accuracy"]:.6f} -> {audit["new"]["accuracy"]:.6f}; '
                  f'Brier {audit["old"]["brier"]:.6f} -> {audit["new"]["brier"]:.6f}')
        print("V28 offline direct contract probability research")
        print("City          Lead Final  V27 Brier  V28 Brier  V27 Acc  V28 Acc  Selected")
        n28=0; ao=an=bo=bn=0.
        for g in result["groups"]:
            v=g.get("v28_direct")
            if not v:
                continue
            old=g["v27_nonlinear"]["selected_final"];new=v["selected_final"];n=old["hours"]
            n28+=n;ao+=n*old["accuracy"];an+=n*new["accuracy"]
            bo+=n*old["brier"];bn+=n*new["brier"]
            print(f'{g["city"]:<13} {g["lead_minutes"]:>3}m {n:>5}'
                  f' {old["brier"]:>10.4f} {new["brier"]:>10.4f}'
                  f' {old["accuracy"]:>8.4f} {new["accuracy"]:>8.4f}  {v["selected"]}')
        if n28:
            print(f"V28 paired final total: {n28}; accuracy {ao/n28:.6f} -> {an/n28:.6f}; "
                  f"Brier {bo/n28:.6f} -> {bn/n28:.6f}")
        else:
            print("V28: INSUFFICIENT_EVIDENCE_OR_FEATURE_CACHE_NOT_LOADED")
        audit=result.get("v28_settlement_balanced",{})
        if audit.get("status")=="RESEARCH_SCORED":
            print(f'V28 settlement-balanced: {audit["unique_settlements"]} city-hours; '
                  f'accuracy {audit["old"]["accuracy"]:.6f} -> {audit["new"]["accuracy"]:.6f}; '
                  f'Brier {audit["old"]["brier"]:.6f} -> {audit["new"]["brier"]:.6f}')
        if a.walkforward:
            wf=result["v29_walkforward"]
            print("V29 exploratory chronological walk-forward audit")
            for i,fold in enumerate(wf["folds"],1):
                m=fold["metrics"]
                print(f'Fold {i}: {fold["test_start"]} to {fold["test_end_exclusive"] or "archive end"} | '
                      f'{m["pairs"]}/{fold["planned_pairs"]} pairs; {m["unique_city_hours"]} city-hours')
            m=wf["metrics"]
            print(f'V29 coverage: {wf["scored_pairs"]}/{wf["planned_pairs"]} planned pairs; {m["unique_city_hours"]} unique city-hours')
            if m["models"]:
                print("Model     Accuracy  Brier     Balanced Acc  Balanced Brier  Balanced LogLoss")
                for version in VERSIONS:
                    v=m["models"][version]
                    print(f'{version:<9} {v["accuracy"]:>8.4f}  {v["brier"]:>8.4f}  '
                          f'{v["balanced_accuracy"]:>12.4f}  {v["balanced_brier"]:>14.4f}  {v["balanced_log_loss"]:>16.4f}')
            else:
                print("V29: INSUFFICIENT_EVIDENCE")
            full=wf["coverage_complete"]
            fm=full["metrics"]
            print("V30 coverage-complete chronological comparison")
            for i,fold in enumerate(wf["folds"],1):
                extra=fold["coverage_complete"]
                print(f'V30 fold {i}: {extra["fallback_pairs"]} restored pairs; sparse policy {extra["sparse_selected"]}')
            print(f'V30 coverage: {full["scored_pairs"]}/{full["planned_pairs"]} planned pairs; '
                  f'{fm["unique_city_hours"]} unique city-hours; {full["fallback_pairs"]} restored pairs')
            if fm["models"]:
                print("Model     Accuracy  Brier     Balanced Acc  Balanced Brier  Balanced LogLoss")
                for version in (*VERSIONS,"V30"):
                    v=fm["models"][version]
                    print(f'{version:<9} {v["accuracy"]:>8.4f}  {v["brier"]:>8.4f}  '
                          f'{v["balanced_accuracy"]:>12.4f}  {v["balanced_brier"]:>14.4f}  {v["balanced_log_loss"]:>16.4f}')
            else:
                print("V30: INSUFFICIENT_EVIDENCE")
            confidence=wf["confidence_audit"]
            print("V31 fixed confidence reliability audit (descriptive; no threshold selection)")
            print("Model    MinConf  Qualified  Coverage   Accuracy  MeanConf   CityHours  BalancedAcc")
            def fmt_conf(value):
                return f"{value:>9.4f}" if value is not None else "      N/A"
            for version,model in confidence["models"].items():
                for threshold,m in model["thresholds"].items():
                    print(f'{version:<8} {threshold:>7} {m["qualified_pairs"]:>10} {m["coverage"]:>9.4f} '
                          f'{fmt_conf(m["accuracy"])} {fmt_conf(m["mean_confidence"])} '
                          f'{m["qualified_city_hours"]:>11} {fmt_conf(m["balanced_accuracy"])}')
                print(f'{version} confidence ECE: {model["ece"]:.6f}')
            decisions=wf["single_decision_audit"]
            print("V32 earliest qualifying forecast per city-hour (descriptive)")
            print(f'Available city-hours: {decisions["available_city_hours"]}')
            print("Model    MinConf  Decisions  Correct  Incorrect   Coverage   Accuracy")
            for version,thresholds in decisions["models"].items():
                for threshold,m in thresholds.items():
                    print(f'{version:<8} {threshold:>7} {m["decisions"]:>10} {m["correct"]:>8} '
                          f'{m["incorrect"]:>10} {m["coverage"]:>10.4f} {fmt_conf(m["accuracy"])}')

            analogue=wf["v40_analogue"]
            print("V40 conditional historical analogue comparison")
            print(f'V40 applied pairs: {analogue["applied_pairs"]}; selected fold/groups: {analogue["selected_groups"]}')
            print("Model    Accuracy  Brier     Balanced Acc  Balanced Brier  LogLoss")
            for version in ("V24","V30","V40"):
                m=analogue["metrics"]["models"].get(version)
                if m:
                    print(f'{version:<8} {m["accuracy"]:>8.4f}  {m["brier"]:>8.4f}  '
                          f'{m["balanced_accuracy"]:>12.4f} {m["balanced_brier"]:>14.4f} {m["log_loss"]:>8.4f}')
            for version,thresholds in analogue["single_decision"]["models"].items():
                m=thresholds["0.90"]
                print(f'V40 90% single-decision {version}: {m["correct"]}/{m["decisions"]} correct; '
                      f'accuracy {fmt_conf(m["accuracy"])}; coverage {m["coverage"]:.4f}')
            boosted=wf["v41_boosted"]
            print("V41 gradient-boosted residual comparison")
            print(f'V41 applied pairs: {boosted["applied_pairs"]}; selected fold/groups: {boosted["selected_groups"]}')
            print("Model    Accuracy  Brier     Balanced Acc  Balanced Brier  LogLoss")
            for version in ("V24","V30","V41"):
                m=boosted["metrics"]["models"].get(version)
                if m:
                    print(f'{version:<8} {m["accuracy"]:>8.4f}  {m["brier"]:>8.4f}  '
                          f'{m["balanced_accuracy"]:>12.4f} {m["balanced_brier"]:>14.4f} {m["log_loss"]:>8.4f}')
            for version,thresholds in boosted["single_decision"]["models"].items():
                m=thresholds["0.90"]
                print(f'V41 90% single-decision {version}: {m["correct"]}/{m["decisions"]} correct; '
                      f'accuracy {fmt_conf(m["accuracy"])}; coverage {m["coverage"]:.4f}')
        print("Feature cache:",result["pair_cache"])
        if result["status"]=="FAST_REPLAY_INCOMPLETE":
            print("Incomplete source coverage; do not compare partial totals with V21.")
    print("Source errors:",json.dumps(result["source_errors"]))
    print("Matched market/horizon pairs:",result["matched_hours"])
    print("Historical assumed receipt delays; no live certification. JSON:",a.output)
    return 0 if result["matched_hours"] and result["status"]!="FAST_REPLAY_INCOMPLETE" else 2


if __name__=="__main__":
    raise SystemExit(main())
