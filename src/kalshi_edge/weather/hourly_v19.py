"""V19 station-resolved physical nowcast, never a production promotion.

NOAA grid samples and airport METAR are proxies for Kalshi HF-ASOS.
Use only actual local receipt timestamps; no missing model grid imputation.
All coefficients and uncertainty scales below are fixed research hypotheses.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

MODEL = "STATION_PHYSICAL_NOWCAST_V19"
GRID_MODELS = ("HRRR", "NBM", "LAMP")
MIN_OBSERVED_WEIGHT = .60


def utc(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.utcoffset() is None:
        raise ValueError("NAIVE_TIME")
    return t.astimezone(timezone.utc)


def number(value, lo, hi):
    if type(value) not in (int, float) or not math.isfinite(value) or not lo <= value <= hi:
        raise ValueError("INVALID_NUMBER")
    return float(value)


def clip(v, lo, hi):
    return max(lo, min(hi, v))


def config_members(config):
    members = config["stations"]
    if not isinstance(members, list) or not 3 <= len(members) <= 20:
        raise ValueError("INVALID_MEMBERSHIP")
    weights = {}
    offsets = {}
    for member in members:
        sid = member["station_id"]
        if not isinstance(sid, str) or not re.fullmatch(r"K[A-Z0-9]{3}1M", sid) or sid in weights:
            raise ValueError("INVALID_MEMBERSHIP")
        weights[sid] = number(member["weight"], 1e-7, 1.)
        offsets[sid] = number(member["offset_c"], -30., 30.)
    total = sum(weights.values())
    ref = number(config["city_reference_c"], -30., 30.)
    if abs(total-1.) > 1e-5 or abs(sum(weights[s]*offsets[s] for s in weights)-ref) > .001:
        raise ValueError("INVALID_CALIBRATION_WEIGHTS")
    return {s:w/total for s,w in weights.items()}, offsets, ref


def station_prediction(evidence):
    """Pure forecast: no settlement or future labels accepted as inputs."""
    asof, target = utc(evidence["asof"]), utc(evidence["target"])
    lead = (target-asof).total_seconds()/60.
    if not 0 < lead <= 65:
        raise ValueError("INVALID_LEAD")
    current = number(evidence["current_index_f"], -129., 159.)
    base_sigma = number(evidence["incumbent_sigma_f"], .001, 30.)
    weights, offsets, ref = config_members(evidence["config"])
    fields = evidence["fields"]
    if not fields or set(fields)-set(GRID_MODELS):
        raise ValueError("NO_PHYSICAL_MODELS")
    grids = {}
    reliability = {}
    for model in sorted(fields):
        field=fields[model]
        run, received = utc(field["run"]), utc(field["received"])
        if not run <= received <= asof < target or asof-run > timedelta(hours=6) or asof-received > timedelta(hours=3):
            raise ValueError("MODEL_CHRONOLOGY")
        if set(field["kelvin"]) != set(weights):
            raise ValueError("GRID_MEMBERSHIP")
        grids[model] = {s:(number(v,150.,350.)-273.15)*1.8+32. for s,v in field["kelvin"].items()}
        reliability[model] = 1./(1.+(asof-run).total_seconds()/7200.)
    total_rel = sum(reliability.values())
    station_means = {}
    station_disagreement = {}
    now_proxies = {}
    observed_weight = 0.
    observations = evidence["observations"]
    if set(observations)-set(weights):
        raise ValueError("OBSERVATION_MEMBERSHIP")
    for sid, weight in weights.items():
        grid = sum(reliability[m]*grids[m][sid] for m in grids)/total_rel
        disagreement = math.sqrt(sum(reliability[m]*(grids[m][sid]-grid)**2 for m in grids)/total_rel)
        station_disagreement[sid] = disagreement
        history = []
        for obs in observations.get(sid, []):
            event, receipt = utc(obs["event"]), utc(obs["received"])
            if not event <= receipt <= asof:
                raise ValueError("OBSERVATION_CHRONOLOGY")
            temp = number(obs["temp_f"], -129., 140.)
            history.append((event,temp))
        history.sort(reverse=True)
        if len({t for t,_ in history}) != len(history):
            raise ValueError("DUPLICATE_OBSERVATION")
        if not history or asof-history[0][0] > timedelta(minutes=90):
            station_means[sid] = grid
            continue
        observed_weight += weight
        event, temp = history[0]
        age = (asof-event).total_seconds()/60.
        slope = 0.
        for older, old_temp in history[1:]:
            gap = (event-older).total_seconds()/60.
            if 15 <= gap <= 120:
                slope = clip((temp-old_temp)*60./gap,-5.,5.)
                break
        now_proxies[sid] = temp + .5*slope*age/60.
        projected = temp + .5*slope*(age+lead)/60.
        # Shrink coarse/stale airport readings toward model guidance.
        gain = clip(.75*math.exp(-age/60.)*(1.-lead/100.),0.,.75)
        station_means[sid] = grid + gain*clip(projected-grid,-8.,8.)
    if observed_weight < MIN_OBSERVED_WEIGHT-1e-9:
        raise ValueError("INSUFFICIENT_OBSERVED_WEIGHT")
    # Exact published member weights and calibration transformation.
    def corrected(s, temp):
        return temp + 1.8*(ref-offsets[s])
    physical_mean = sum(weights[s]*corrected(s,v) for s,v in station_means.items())
    proxy_now = sum(weights[s]*corrected(s,v) for s,v in now_proxies.items())/observed_weight
    # The live canonical index anchors remaining aggregate sensor/grid bias.
    anchor = .6*observed_weight*math.exp(-lead/60.)*clip(current-proxy_now,-4.,4.)
    mean = clip(physical_mean+anchor,-129.,159.)
    # Treat grid disagreement as correlated across stations, not independent
    # errors that vanish by dividing by sqrt(number of stations).
    spread = sum(weights[s]*station_disagreement[s] for s in weights)
    common_floor = max(.45, .65*base_sigma)
    sigma = min(30.,math.sqrt(common_floor**2+spread**2+
                  (.9*(1.-observed_weight))**2+(.55 if len(grids)==1 else 0.)**2))
    return dict(model_kind=MODEL,mean_f=mean,sigma_f=sigma,
                observed_weight=observed_weight,models=sorted(grids),
                station_predictions_f=station_means,station_disagreement_f=station_disagreement,
                anchor_adjustment_f=anchor,uncertainty_calibrated=False)


def read_station_inputs(conn, frozen, *, require_fields=True):
    """Read exact config, archived grid members, and original METAR receipts."""
    city, cfg = frozen["city"], frozen["source_config_version"]
    target, asof = utc(frozen["target_utc"]), utc(frozen["asof"])
    target_ms, asof_ms = int(target.timestamp()*1000), int(asof.timestamp()*1000)
    active = conn.execute("""SELECT config_version,config_sha256,config_json
      FROM weather_hourly_physics_calibrations WHERE city=? AND
      effective_at_ms<=? AND published_at_ms<=? AND received_at<=?
      ORDER BY effective_at_ms DESC LIMIT 1""",
      (city,target_ms,asof_ms,asof.isoformat())).fetchone()
    if active is None or active[0] != cfg:
        raise ValueError("NO_MATCHING_RECEIVED_CALIBRATION")
    config = json.loads(active[2])
    from .hourly_physics import _canonical, aggregate_index_celsius
    digest = config.pop("config_sha256")
    if (digest != active[1] or hashlib.sha256(_canonical(config).encode()).hexdigest()!=digest
            or config["city"]!=city or config["version"]!=cfg or
            config["effective_at_ms"]>target_ms or config["published_at_ms"]>asof_ms):
        raise ValueError("INVALID_CALIBRATION_DIGEST")
    config["config_sha256"] = digest
    weights, _, _ = config_members(config)
    fields = {}
    for model, run, receipt, index_f, sha, raw, coord in (conn.execute(
        """SELECT model,model_run_at,received_at,index_f,nwp_field_sha256,
        sampled_station_kelvin_json,coordinate_source
        FROM weather_hourly_physics_forecasts WHERE city=? AND target_utc=?
        AND config_version=? AND config_sha256=? AND received_at<=?
        ORDER BY model_run_at DESC,received_at DESC""",
        (city,target.isoformat(),cfg,digest,asof.isoformat())) if require_fields else ()):
        if model not in GRID_MODELS or model in fields:
            continue
        cycle, received = utc(run), utc(receipt)
        if not cycle<=received<=asof or asof-cycle>timedelta(hours=6) or asof-received>timedelta(hours=3):
            continue
        expected_coord = ("NOAA_LAMP_ICAO_STATION_PROXY" if model=="LAMP" else "AWC_ICAO_AIRPORT_PROXY_NOT_HF_SENSOR_LOCATION")
        if not isinstance(sha,str) or not re.fullmatch(r"[0-9a-f]{64}",sha) or coord!=expected_coord:
            raise ValueError("INVALID_GRID_PROVENANCE")
        kelvin = json.loads(raw)
        if set(kelvin)!=set(weights):
            raise ValueError("GRID_MEMBERSHIP")
        recalculated = 32+1.8*aggregate_index_celsius(config,{s:number(k,150.,350.)-273.15 for s,k in kelvin.items()})
        if abs(recalculated-number(index_f,-129.,159.))>.001:
            raise ValueError("GRID_INDEX_MISMATCH")
        fields[model]=dict(run=run,received=receipt,kelvin=kelvin,field_sha256=sha)
    if require_fields and not fields:
        raise ValueError("NO_RECEIVED_GRID_FIELDS")
    observations = {}
    for sid in weights:
        history = []
        seen = set()
        for event, receipt, raw in conn.execute("""SELECT event_time,received_at,payload
            FROM samples WHERE station=? AND source='METAR' AND event_time>=?
            AND event_time<=? AND received_at<=?
            ORDER BY event_time DESC,received_at ASC LIMIT 100""",
            (sid[:-2],(asof-timedelta(hours=3,minutes=30)).isoformat(),
             asof.isoformat(),asof.isoformat())):
            event_time, received = utc(event), utc(receipt)
            if not event_time<=received<=asof:
                raise ValueError("OBSERVATION_CHRONOLOGY")
            if event_time in seen:
                continue
            payload = json.loads(raw)
            if payload.get("source")!="AWC_METAR":
                continue
            history.append(dict(event=event,received=receipt,
                temp_f=number(payload["temp_f"],-129.,140.),raw=payload.get("raw","")))
            seen.add(event_time)
        if history:
            observations[sid]=history
    return dict(config=config,fields=fields,observations=observations,
        asof=asof.isoformat(),target=target.isoformat(),
        current_index_f=json.loads(frozen["index_payload"])["v"],
        incumbent_sigma_f=frozen["sigma_f"])


def freeze_v19(conn, frozen):
    try:
        evidence=read_station_inputs(conn,frozen)
        return dict(status="READY_RESEARCH",evidence=evidence,
                    prediction=station_prediction(evidence))
    except (sqlite3.Error,ValueError,KeyError,TypeError,OverflowError,AttributeError) as exc:
        return dict(status="UNAVAILABLE",reason=f"{type(exc).__name__}: {exc}"[:180])


def compare_database(path, *, replay=False):
    from .hourly_forward import _frozen, _outcome
    from .hourly_ensemble_challenger import scores
    result=dict(status="NO_LOCAL_DATABASE",mode="RECEIPT_SAFE_RETROSPECTIVE_REPLAY" if replay else "PROSPECTIVELY_FROZEN_V19",
                groups=[],unavailable={},eligible_for_live_promotion=False,real_orders_enabled=False)
    if not path.is_file():
        return result
    grouped=defaultdict(list)
    unavailable=Counter()
    health=path.parent/"collector-status.json"
    if health.is_file() and health.stat().st_size<=64000:
        try:
            h=json.loads(health.read_text(encoding="utf-8"))
            result["collector_health"]={k:h.get(k) for k in ("updated_at","decoder","hourly_lamp","hourly_physics","feeds")}
        except (ValueError,OSError,AttributeError):
            result["collector_health"]="UNREADABLE"
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=10)) as conn:
        conn.execute("PRAGMA query_only=ON")
        tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        result["source_counts"]={}
        for table in ("weather_hourly_physics_calibrations","weather_hourly_physics_forecasts","samples",
                      "weather_hourly_forward_snapshots","weather_hourly_forward_outcomes"):
            if table in tables:
                result["source_counts"][table]=conn.execute("SELECT COUNT(*) FROM "+table).fetchone()[0]
        if "weather_hourly_physics_forecasts" in tables:
            result["physical_model_counts"]={m:n for m,n in conn.execute("SELECT model,COUNT(*) FROM weather_hourly_physics_forecasts GROUP BY model")}
        if "samples" in tables:
            result["metar_stations"]=[r[0] for r in conn.execute("SELECT DISTINCT station FROM samples WHERE source='METAR' ORDER BY station")]
        if "weather_hourly_forward_snapshots" in tables:
            snapshot_status=Counter()
            for (raw,) in conn.execute("SELECT forecast_json FROM weather_hourly_forward_snapshots"):
                snap=json.loads(raw)
                v=snap.get("v19",{"status":"PREDATES_V19"})
                snapshot_status[v.get("status","INVALID")]+=1
            result["snapshot_status"]=dict(snapshot_status)
        if not {"weather_hourly_forward_snapshots","weather_hourly_forward_outcomes"}<=tables:
            result["status"]="NO_FROZEN_PAIRS"
            return result
        query="""SELECT s.city,s.event_ticker,s.market_ticker,s.target_utc,s.lead_bucket,s.asof,s.forecast_json,s.forecast_sha,
            o.result,o.observed_index_f,o.observed_event_ms,o.checked_at,o.index_config_version,o.source_index_raw,o.source_index_sha,o.market_raw,o.market_sha
            FROM weather_hourly_forward_snapshots s JOIN weather_hourly_forward_outcomes o
            ON s.city=o.city AND s.event_ticker=o.event_ticker AND s.market_ticker=o.market_ticker"""
        for city,event,ticker,target,lead,asof,raw,digest,*outcome in conn.execute(query):
            f=_frozen(raw,digest)
            if (f["city"],f["event_ticker"],f["market_ticker"],f["target_utc"],f["lead_bucket"],f["asof"])!=(city,event,ticker,target,lead,asof):
                raise ValueError("INVALID_FORWARD_IDENTITY")
            v=freeze_v19(conn,f) if replay else f.get("v19",{"status":"UNAVAILABLE","reason":"PREDATES_V19"})
            if v["status"]!="READY_RESEARCH":
                unavailable[v.get("reason","UNAVAILABLE")]+=1
                continue
            e=v["evidence"]
            if utc(e["asof"])!=utc(asof) or utc(e["target"])!=utc(target) or e["config"]["version"]!=f["source_config_version"] or e["config"]["city"]!=city or e["current_index_f"]!=json.loads(f["index_payload"])["v"] or e["incumbent_sigma_f"]!=f["sigma_f"]:
                raise ValueError("V19_FROZEN_INPUT_MISMATCH")
            p=station_prediction(e)
            if p!=v["prediction"]:
                raise ValueError("V19_FROZEN_PREDICTION_MISMATCH")
            verified=_outcome(tuple(outcome),f)
            if verified is None:
                unavailable["UNVERIFIED_OUTCOME"]+=1
                continue
            y,actual=verified
            probability=.5*math.erfc((f["threshold_f"]-p["mean_f"])/(math.sqrt(2)*p["sigma_f"]))
            old=dict(mean=f["predicted_index_f"],sigma=f["sigma_f"],p=f["probability_yes"],actual=actual,outcome=y)
            new=dict(mean=p["mean_f"],sigma=p["sigma_f"],p=probability,actual=actual,outcome=y)
            grouped[(city,lead,f["source_config_version"],f["model_kind"])].append((old,new,p["observed_weight"]))
    for key, pairs in sorted(grouped.items()):
        old,new,coverage=zip(*pairs)
        result["groups"].append(dict(city=key[0],lead_minutes=key[1],configuration=key[2],
            incumbent_model=key[3],hours=len(pairs),mean_observed_weight=sum(coverage)/len(coverage),
            incumbent=scores(old),candidate=scores(new),
            evidence="DESCRIPTIVE_ONLY" if len(pairs)<24 else "RESEARCH_ONLY"))
    result["unavailable"]=dict(unavailable)
    result["matched_hours"]=sum(g["hours"] for g in result["groups"])
    result["status"]="RESEARCH_SCORED" if result["groups"] else "NO_ELIGIBLE_STATION_PAIRS"
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",type=Path,default=Path("data/weather/weatheredge.sqlite3"))
    parser.add_argument("--replay",action="store_true",help="Research only: rebuild from prior local receipts")
    args=parser.parse_args()
    try:
        result=compare_database(args.db,replay=args.replay)
    except (sqlite3.Error,ValueError,KeyError,TypeError,OSError,OverflowError) as exc:
        result=dict(status="SOURCE_AUDIT_ERROR",reason=str(exc),eligible_for_live_promotion=False,real_orders_enabled=False)
    print(json.dumps(result,indent=2,allow_nan=False))
    return int(result["status"]=="SOURCE_AUDIT_ERROR")


if __name__=="__main__":
    raise SystemExit(main())
