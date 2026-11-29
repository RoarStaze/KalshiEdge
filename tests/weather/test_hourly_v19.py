"""V19 station-level nowcast invariants (synthetic fixtures, not accuracy)."""
from datetime import datetime, timedelta, timezone
import math
import pytest

from kalshi_edge.weather.hourly_v19 import station_prediction, read_station_inputs

AT=datetime(2026,11,28,1,30,tzinfo=timezone.utc)
TARGET=AT+timedelta(minutes=30)
IDS=("KAAA1M","KBBB1M","KCCC1M")
CFG={"stations":[{"station_id":s,"weight":w,"offset_c":b}
      for s,w,b in zip(IDS,(.5,.3,.2),(1.,-1.,0.))],
     "city_reference_c":.2}

def source():
    fields={m:{"run":(AT-timedelta(hours=2)).isoformat(),
              "received":(AT-timedelta(minutes=5)).isoformat(),
              "kelvin":dict(zip(IDS,values))}
        for m,values in (("HRRR",(280.,282.,284.)),("NBM",(282.,284.,286.)))}
    obs={sid:[{"event":(AT-timedelta(minutes=5)).isoformat(),
               "received":AT.isoformat(),"temp_f":47.+i*3},
              {"event":(AT-timedelta(minutes=35)).isoformat(),
               "received":(AT-timedelta(minutes=30)).isoformat(),"temp_f":46.+i*3}]
         for i,sid in enumerate(IDS)}
    return dict(config=CFG,fields=fields,observations=obs,asof=AT.isoformat(),
                target=TARGET.isoformat(),current_index_f=50.,incumbent_sigma_f=1.2)

def test_station_projection_uses_every_weighted_member():
    evidence=source()
    p=station_prediction(evidence)
    assert p["model_kind"]=="STATION_PHYSICAL_NOWCAST_V19"
    assert p["observed_weight"]==pytest.approx(1.)
    assert set(p["station_predictions_f"])==set(IDS)
    assert math.isfinite(p["mean_f"]) and p["sigma_f"]>0
    changed=source()
    for model in changed["fields"].values():
        model["kelvin"][IDS[0]]+=4.
    assert station_prediction(changed)["mean_f"]>p["mean_f"]

def test_future_forecast_and_future_metar_rejected():
    e=source()
    e["fields"]["HRRR"]["received"]=TARGET.isoformat()
    with pytest.raises(ValueError,match="MODEL_CHRONOLOGY"):
        station_prediction(e)
    e=source()
    e["observations"][IDS[0]][0]["received"]=TARGET.isoformat()
    with pytest.raises(ValueError,match="OBSERVATION_CHRONOLOGY"):
        station_prediction(e)

def test_missing_station_grid_and_insufficient_observations_rejected():
    e=source()
    del e["fields"]["HRRR"]["kelvin"][IDS[0]]
    with pytest.raises(ValueError,match="MEMBERSHIP"):
        station_prediction(e)
    e=source()
    e["observations"]={IDS[2]:e["observations"][IDS[2]]}
    with pytest.raises(ValueError,match="OBSERVED_WEIGHT"):
        station_prediction(e)

def test_missing_database_tables_are_not_synthetic_forecasts():
    import sqlite3
    with sqlite3.connect(":memory:") as conn:
        with pytest.raises((ValueError,sqlite3.Error)):
            read_station_inputs(conn,{"city":"nyc","target_utc":TARGET.isoformat(),
                 "asof":AT.isoformat(),"source_config_version":"missing",
                 "index_payload":'{"v":50}',"sigma_f":1.2})


def test_lamp_can_forecast_without_grib_and_serialization_is_deterministic():
    import json
    e=source()
    e["fields"]["LAMP"]=e["fields"]["NBM"].copy()
    before=station_prediction(e)
    assert before==station_prediction(json.loads(json.dumps(e,sort_keys=True)))
    e["fields"]={"LAMP":e["fields"]["LAMP"]}
    assert station_prediction(e)["models"]==["LAMP"]


def test_constituent_metar_is_explicitly_opted_in():
    from kalshi_edge.weather.collection import parse_awc_metar
    row={"icaoId":"KLGA","obsTime":int(AT.timestamp()),"temp":7.}
    with pytest.raises(ValueError,match="unrecognized station"):
        parse_awc_metar(row,AT)
    parsed=parse_awc_metar(row,AT,allowed_stations={"KLGA"})
    assert parsed["station"]=="KLGA"
    assert parsed["temp_f"]==pytest.approx(44.6)
