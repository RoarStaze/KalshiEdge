import hashlib
import json
import pytest
from kalshi_edge.weather.hourly_fast_cache import recover_asos

URL='https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py'

def fixture(tmp_path):
    cache=tmp_path/'cache'/'station'; cache.mkdir(parents=True)
    params=[['station','AAA'],['station','BBB'],['data','tmpf'],['year1','2026']]
    raw=b'station,valid,tmpf\nAAA,2026-11-28 12:00,51\nBBB,2026-11-28 12:00,52\n'
    key=hashlib.sha256(json.dumps([URL,params],sort_keys=True).encode()).hexdigest()
    file=cache/(key+'.raw');file.write_bytes(raw)
    report={'mode':'V19_ARCHIVED_LAMP_ASOS_RESEARCH','sources':[dict(url=URL,params=params,sha256=hashlib.sha256(raw).hexdigest())]}
    (tmp_path/'v21-historical.json').write_text(json.dumps(report))
    return cache,file,raw

def test_superset_cache(tmp_path):
    cache,_,raw=fixture(tmp_path)
    result=recover_asos(cache,URL,[('station','BBB'),('data','tmpf'),('year1','2026')])
    assert result[0]==raw
    assert result[1]=={'KAAA','KBBB'}

def test_reject_wrong_window_and_station(tmp_path):
    cache,_,_=fixture(tmp_path)
    for params in [[('station','BBB'),('data','tmpf'),('year1','2025')],[('station','CCC'),('data','tmpf'),('year1','2026')]]:
        with pytest.raises(ValueError,match='FAST_STATION_CACHE_MISS'):
            recover_asos(cache,URL,params)

def test_reject_corrupt_raw(tmp_path):
    cache,file,_=fixture(tmp_path);file.write_bytes(b'corrupt')
    with pytest.raises(ValueError,match='FAST_STATION_CACHE_MISS'):
        recover_asos(cache,URL,[('station','BBB'),('data','tmpf'),('year1','2026')])
