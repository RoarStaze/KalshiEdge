from datetime import datetime,timedelta,timezone
import pytest
from kalshi_edge.weather.hourly_v22_nwp import cycle_plan, nwp_delta, fit_nwp, forecast_nwp

T=datetime(2026,11,28,12,tzinfo=timezone.utc)
W={"KAAA1M":.5,"KBBB1M":.3,"KCCC1M":.2}

def test_cycle_plan_does_not_use_future_or_analysis_fields():
    run,valid=cycle_plan(T,T-timedelta(minutes=70),T-timedelta(hours=1))
    assert run==T-timedelta(hours=3)
    assert valid==(T-timedelta(hours=2),T-timedelta(hours=1),T)
    assert cycle_plan(T,T-timedelta(minutes=70),T-timedelta(hours=1,seconds=1)) is None

def test_same_cycle_nwp_weighted_tendency():
    run=T-timedelta(hours=3)
    data={T-timedelta(hours=1):{s:280. for s in W},T:{s:282. for s in W}}
    calls=[]
    def read(model,cycle,valid):
        calls.append((model,cycle,valid))
        return data[valid]
    delta=nwp_delta(read,"HRRR",T,T-timedelta(minutes=30),T-timedelta(minutes=20),W)
    assert delta==pytest.approx(1.8)
    assert all(m=="HRRR" and r==run for m,r,v in calls)
    del data[T]["KAAA1M"]
    assert nwp_delta(read,"HRRR",T,T-timedelta(minutes=30),T-timedelta(minutes=20),W) is None

def test_fit_and_forecast_do_not_use_final_labels():
    base={"current":50.,"mean":49.,"sigma":1.,"strike":51.,"p":.2,"outcome":1}
    pred={"v22_deltas":{"HRRR":2.,"NBM":1.5}}
    rows=[(base,pred,base)]*60
    fit=fit_nwp(rows)
    assert fit["weight"]>0
    f=forecast_nwp(base,pred,base,fit)
    assert f["p"]>base["p"]
    assert f["p"]==forecast_nwp(dict(base,outcome=0),pred,base,fit)["p"]
    assert forecast_nwp(base,{"v22_deltas":{}},base,fit)==base
    assert fit_nwp(rows[:12])["weight"]==0.


def test_sample_cache_resumes_and_detects_tampering(tmp_path,monkeypatch):
    import json
    import importlib.util
    import kalshi_edge.weather.hourly_v22_nwp as module
    monkeypatch.setattr(importlib.util,"find_spec",lambda name:object())
    calls=[]
    async def fetch(client,url):
        calls.append(url)
        return b"GRIBfixture"
    def decode(data,coords,*,expected_run,expected_valid_at):
        assert expected_run==T-timedelta(hours=3)
        assert expected_valid_at==T
        return {sid:280. for sid in coords}
    monkeypatch.setattr(module,"fetch_grib_temperature",fetch)
    monkeypatch.setattr(module,"decode_station_temperatures",decode)
    coords={sid:(40.,-90.) for sid in W}
    run=T-timedelta(hours=3)
    a=module.FieldArchive(None,tmp_path,coords)
    assert a.read("HRRR",run,T)=={sid:280. for sid in W}
    b=module.FieldArchive(None,tmp_path,coords)
    assert b.read("HRRR",run,T)=={sid:280. for sid in W}
    assert len(calls)==1 and b.stats["cache_hits"]==1
    cache=next(tmp_path.glob("*.json"))
    record=json.loads(cache.read_text())
    record["kelvin"]["KAAA1M"]=285.
    cache.write_text(json.dumps(record))
    c=module.FieldArchive(None,tmp_path,coords)
    assert c.read("HRRR",run,T) is None
    assert c.stats["failed_fields"]==1
