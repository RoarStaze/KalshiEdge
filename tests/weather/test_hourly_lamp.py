from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_lamp import parse_lamp_bulletin, lamp_url

RUN=datetime(2026,11,28,23,30,tzinfo=timezone.utc)
TEXT=""" KAAA   GFS LAMP GUIDANCE   11/28/2026  2330 UTC
 UTC  00 01 02
 TMP  42 41 40
 KBBB   GFS LAMP GUIDANCE   11/28/2026  2330 UTC
 UTC  00 01 02
 TMP  45 44 43
"""

def test_bulletin_uses_exact_station_cycle_and_next_day_validity():
    out=parse_lamp_bulletin(TEXT,RUN,{"KAAA","KBBB"})
    t=RUN.replace(minute=0)+timedelta(hours=1)
    assert out["KAAA"][t]==42.
    assert out["KBBB"][t+timedelta(hours=1)]==44.
    assert lamp_url(RUN)==("https://nomads.ncep.noaa.gov/pub/data/nccf/com/lmp/prod/"
                           "lmp.20261128/lmp.t2330z.lavtxt.ascii")

def test_wrong_cycle_missing_or_inconsistent_temperature_rows_not_accepted():
    assert parse_lamp_bulletin(TEXT,RUN-timedelta(hours=1),{"KAAA"})=={}
    assert parse_lamp_bulletin(TEXT.replace("42 41 40","42 999 40"),RUN,{"KAAA"})["KAAA"].get(RUN.replace(minute=0)+timedelta(hours=2)) is None
    assert parse_lamp_bulletin(TEXT.replace("00 01 02","00 02 03"),RUN,{"KAAA"})=={}


def test_shadow_collection_keeps_past_valid_fields_separate_from_production(tmp_path):
    import asyncio
    import sqlite3
    import httpx
    from kalshi_edge.weather.hourly_lamp import collect_lamp_once
    now=datetime(2026,11,29,6,2,tzinfo=timezone.utc)
    effective=int((now-timedelta(days=7)).timestamp()*1000)
    def api(request):
        if request.url.path.endswith("/calibrations"):
            city=request.url.path.split("/")[-2]
            return httpx.Response(200,json={"city":city,"units":"celsius","calibrations":[{
                "config_version":city+"-temperature-v1.1",
                "effective_at_ms":effective,"published_at_ms":effective-86400000,
                "city_reference_c":.05,"stations":[
                    {"station_id":"KAAA1M","weight":.5,"offset_c":.2},
                    {"station_id":"KBBB1M","weight":.3,"offset_c":-.5},
                    {"station_id":"KCCC1M","weight":.2,"offset_c":.5}],
                "change_reason":"weekly","calibration_window_start_ms":effective-7*86400000,
                "calibration_window_end_ms":effective-1}]})
        assert request.url.path.endswith("lmp.t0430z.lavtxt.ascii")
        text="".join(f" {s}   GFS LAMP GUIDANCE   11/29/2026  0430 UTC\n UTC  05 06 07 08\n TMP  42 41 40 39\n"
                     for s in ("KAAA","KBBB","KCCC"))
        return httpx.Response(200,text=text)
    path=tmp_path/"weatheredge.sqlite3"
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(api)) as client:
            return await collect_lamp_once(path,client=client,clock=lambda:now,shadow_anchors=True)
    report=asyncio.run(run())
    assert report["state"]=="READY_RESEARCH" and report["rows"]==16
    assert asyncio.run(run())["rows"]==0
    with sqlite3.connect(path) as conn:
        rows=conn.execute("SELECT target_utc,received_at,model_run_at,nwp_field_sha256 FROM weather_hourly_shadow_lamp WHERE city='chicago' ORDER BY target_utc").fetchall()
        assert len(rows)==4
        assert rows[0][0]==datetime(2026,11,29,5,tzinfo=timezone.utc).isoformat()
        assert rows[0][1]==now.isoformat()
        assert len({r[2] for r in rows})==len({r[3] for r in rows})==1
        assert conn.execute("SELECT COUNT(*) FROM weather_hourly_physics_forecasts").fetchone()[0]==0
