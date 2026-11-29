"""Independent decoder-free NOAA LAMP station forecast collector.

Uses the documented CONUS hourly ASCII bulletin; only exact station, cycle
and valid-hour values are stored. A missing station never gets imputed.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from .hourly_physics import (API, MAX_RESPONSE, _canonical, _init,
    _store_calibration_history, aggregate_index_celsius, parse_calibrations,
    select_calibration)

NOMADS="https://nomads.ncep.noaa.gov/pub/data/nccf/com/lmp/prod"
HEADER=re.compile(r"^\s*(K[A-Z0-9]{3})\s+(?:[A-Z0-9]{3,4}\s+)?GFS LAMP GUIDANCE\s+(\d{1,2}/\d{1,2}/\d{4})\s+(\d{4})\s+UTC\s*$")
MAX_BULLETIN=12_000_000


def lamp_url(run):
    if run.utcoffset() is None or run.utcoffset()!=timedelta(0) or run.minute!=30 or run.second or run.microsecond:
        raise ValueError("INVALID_LAMP_CYCLE")
    return f"{NOMADS}/lmp.{run:%Y%m%d}/lmp.t{run:%H%M}z.lavtxt.ascii"


def parse_lamp_bulletin(text, run, requested):
    """Parse hourly UTC/TMP columns, including midnight rollover."""
    first=run.replace(minute=0)+timedelta(hours=1)
    result={}
    station=None
    hours=None
    duplicates=set()
    for line in text.splitlines():
        match=HEADER.fullmatch(line)
        if match:
            code,date,cycle=match.groups()
            issued=datetime.strptime(date+" "+cycle,"%m/%d/%Y %H%M").replace(tzinfo=timezone.utc)
            station=code if code in requested and issued==run else None
            hours=None
            continue
        if "LAMP GUIDANCE" in line:
            station=None
            hours=None
            continue
        if station is None:
            continue
        fields=line.split()
        if not fields:
            continue
        if fields[0]=="UTC":
            tokens=fields[1:]
            if not 1<=len(tokens)<=38 or any(not re.fullmatch(r"\d{2}",x) for x in tokens):
                hours=None
                continue
            valid=[first+timedelta(hours=i) for i in range(len(tokens))]
            hours=valid if [v.hour for v in valid]==[int(x) for x in tokens] else None
        elif fields[0]=="TMP" and hours is not None:
            tokens=fields[1:]
            if len(tokens)!=len(hours):
                # Official MOS rows use three-character columns; signed
                # values can touch adjacent fields in very cold weather.
                raw=line.lstrip()[3:].rstrip()
                tokens=[raw[i:i+3].strip() for i in range(0,len(raw),3)]
            if len(tokens)==len(hours):
                values={}
                for valid,value in zip(hours,tokens):
                    if re.fullmatch(r"-?\d{1,3}",value) and -129<=int(value)<=140:
                        values[valid]=float(value)
                if station in result:
                    duplicates.add(station)
                else:
                    result[station]=values
            station=None
            hours=None
    return {s:v for s,v in result.items() if s not in duplicates}


async def collect_lamp_once(db_path: Path, *, client=None, clock=None, shadow_anchors=False):
    """Fetch future fields, or separately retain past-valid shadow anchor fields."""
    clock=clock or (lambda:datetime.now(timezone.utc))
    start=clock()
    if start.utcoffset() is None:
        raise ValueError("NAIVE_TIME")
    start=start.astimezone(timezone.utc)
    owns=client is None
    if owns:
        client=httpx.AsyncClient(timeout=35,follow_redirects=False,
            headers={"User-Agent":"KalshiEdge-V19-LAMP-Research/1.0"})
    result=dict(state="UNAVAILABLE",cities={},rows=0,real_orders_enabled=False)
    try:
        configs={}
        responses={}
        first=start.replace(minute=0,second=0,microsecond=0)+timedelta(hours=1)
        targets=(first,first+timedelta(hours=1))
        if shadow_anchors:
            from .hourly_v38_lamp_anchor import shadow_window
            targets,shadow_run=shadow_window(start)
        for city in ("chicago","nyc","la-coastal","miami"):
            try:
                resp=await client.get(f"{API}/live_data/weather/{city}/calibrations")
                resp.raise_for_status()
                if len(resp.content)>MAX_RESPONSE:
                    raise ValueError("OVERSIZED_CALIBRATIONS")
                timeline=parse_calibrations(resp.json(),city)
                received=clock().astimezone(timezone.utc)
                cfg=select_calibration(timeline,first,received)
                if cfg is None:
                    raise ValueError("NO_EFFECTIVE_CONFIG")
                configs[city]=(timeline,cfg)
                responses[city]=hashlib.sha256(resp.content).hexdigest()
            except (httpx.HTTPError,ValueError,KeyError,TypeError,OverflowError) as exc:
                result["cities"][city]={"state":"UNAVAILABLE","reason":str(exc)[:160]}
        if not configs:
            return result
        receipt=clock().astimezone(timezone.utc)
        _store_calibration_history(db_path,configs,responses,receipt)
        chosen={}
        for city,(timeline,_) in configs.items():
            for target in targets:
                cfg=select_calibration(timeline,target,receipt)
                if cfg is not None:
                    chosen[(city,target)]=cfg
        stations={m["station_id"][:-2] for c in chosen.values() for m in c["stations"]}
        if not stations:
            return result
        run=start.replace(minute=30,second=0,microsecond=0)
        if run>start:
            run-=timedelta(hours=1)
        if shadow_anchors:
            run=shadow_run
        parsed={}
        last_error="NO_LAMP_BULLETIN"
        for ago in (0,1,2):
            candidate=run-timedelta(hours=ago)
            try:
                response=await client.get(lamp_url(candidate))
                response.raise_for_status()
                if len(response.content)>MAX_BULLETIN:
                    raise ValueError("OVERSIZED_LAMP_BULLETIN")
                parsed=parse_lamp_bulletin(response.text,candidate,stations)
                if not parsed:
                    raise ValueError("NO_MATCHING_LAMP_STATION_ROWS")
                received=clock().astimezone(timezone.utc)
                if received<candidate:
                    raise ValueError("LAMP_RECEIPT_BEFORE_CYCLE")
                run=candidate
                sha=hashlib.sha256(response.content).hexdigest()
                break
            except (httpx.HTTPError,ValueError,KeyError,TypeError,OverflowError) as exc:
                parsed={}
                last_error=f"{type(exc).__name__}: {exc}"[:180]
        if not parsed:
            result["reason"]=last_error
            return result
        writes=[]
        for (city,target),cfg in chosen.items():
            if (not shadow_anchors and received>=target) or run>=target:
                continue
            values={}
            for m in cfg["stations"]:
                sid=m["station_id"]
                value=parsed.get(sid[:-2],{}).get(target)
                if value is not None:
                    values[sid]=(value-32.)/1.8+273.15
            if len(values)!=len(cfg["stations"]):
                result["cities"].setdefault(city,{"state":"INCOMPLETE_LAMP_MEMBERSHIP","missing":len(cfg["stations"])-len(values)})
                continue
            index=32+1.8*aggregate_index_celsius(cfg,{s:k-273.15 for s,k in values.items()})
            writes.append((city,target.isoformat(),"LAMP",run.isoformat(),received.isoformat(),
                cfg["version"],cfg["config_sha256"],index,sha,_canonical(values),"NOAA_LAMP_ICAO_STATION_PROXY"))
            entry=result["cities"].setdefault(city,{"state":"READY_RESEARCH","targets":[]})
            if entry.get("state")!="READY_RESEARCH":
                entry={"state":"READY_RESEARCH","targets":[]}
                result["cities"][city]=entry
            entry["targets"].append(target.isoformat())
        with closing(sqlite3.connect(db_path,timeout=10)) as conn:
            _init(conn)
            table='weather_hourly_physics_forecasts'
            if shadow_anchors:
                table='weather_hourly_shadow_lamp'
                conn.execute("""CREATE TABLE IF NOT EXISTS weather_hourly_shadow_lamp AS
                    SELECT * FROM weather_hourly_physics_forecasts WHERE 0""")
                conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS shadow_lamp_identity
                    ON weather_hourly_shadow_lamp(city,target_utc,model,model_run_at,config_sha256)""")
            for row in writes:
                if conn.execute(f"""SELECT 1 FROM {table}
                    WHERE city=? AND target_utc=? AND model=? AND model_run_at=?
                    AND config_sha256=? LIMIT 1""",(row[0],row[1],row[2],row[3],row[6])).fetchone():
                    continue
                cur=conn.execute(f"""INSERT OR IGNORE INTO {table}
                    (city,target_utc,model,model_run_at,received_at,config_version,
                     config_sha256,index_f,nwp_field_sha256,sampled_station_kelvin_json,coordinate_source)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""",row)
                result["rows"]+=cur.rowcount
            conn.commit()
        result.update(state="READY_RESEARCH" if writes else "INCOMPLETE_LAMP_MEMBERSHIP",
                      model_run_at=run.isoformat(),received_at=received.isoformat(),
                      requested_stations=len(stations),parsed_stations=len(parsed),shadow_anchors=shadow_anchors)
        return result
    finally:
        if owns:
            await client.aclose()
