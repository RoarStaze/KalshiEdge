from datetime import datetime, timedelta, timezone
import asyncio
import sqlite3
import json
from kalshi_edge.weather.hourly_v37_refresh import index_status, refresh_index

T = datetime(2026, 11, 29, 6, tzinfo=timezone.utc)


def db(path):
    with sqlite3.connect(path) as c:
        c.execute('CREATE TABLE weather_hourly_index(city,event_ms,received_at,temp_f,status,config_version,source_sha,payload)')


def insert(path, age, receipt_age, *, city='chicago', basis=None):
    event = int((T-timedelta(minutes=age)).timestamp()*1000)
    raw = dict(t=event,v=50.,status='normal',contributors=3)
    if basis: raw['receipt_basis']=basis
    with sqlite3.connect(path) as c:
        c.execute('INSERT INTO weather_hourly_index VALUES(?,?,?,?,?,?,?,?)',
                  (city,event,(T-timedelta(minutes=receipt_age)).isoformat(),50.,'normal','c1','a'*64,json.dumps(raw)))


def test_index_status_distinguishes_event_and_receipt_age(tmp_path):
    p=tmp_path/'db.sqlite';db(p);insert(p,35,1)
    a=index_status(p,'chicago',T)
    assert a['status']=='STALE_CURRENT_INDEX'
    assert a['event_age_minutes']==35.
    assert a['receipt_age_minutes']==1.
    assert a['config_version']=='c1'
    assert index_status(p,'nyc',T)['status']=='NO_RECEIVED_INDEX'


def test_future_and_backfilled_rows_do_not_mask_stale_data(tmp_path):
    p=tmp_path/'db.sqlite';db(p);insert(p,35,1);insert(p,2,-1);insert(p,3,1,basis='backfill')
    a=index_status(p,'chicago',T)
    assert a['event_age_minutes']==35.
    assert a['status']=='STALE_CURRENT_INDEX'


def test_refresh_rechecks_at_actual_completion_time(tmp_path):
    p=tmp_path/'db.sqlite';db(p);insert(p,35,1)
    times=iter([T,T+timedelta(minutes=2)])
    async def collector(path):
        assert path==p
        insert(path,1,0)
        return {'cities':{'chicago':{'state':'READY'}},'real_orders_enabled':False}
    r=asyncio.run(refresh_index(p,collector=collector,clock=lambda:next(times)))
    assert r['before']['chicago']['status']=='STALE_CURRENT_INDEX'
    assert r['after']['chicago']['event_age_minutes']==3.
    assert r['after']['chicago']['status']=='FRESH_CURRENT_INDEX'
    assert r['completed_at']==(T+timedelta(minutes=2)).isoformat()
    assert r['collector']['cities']['chicago']['state']=='READY'


def test_missing_database_is_not_created_by_inspection(tmp_path):
    p=tmp_path/'missing.sqlite'
    assert index_status(p,'chicago',T)['status']=='DATABASE_MISSING'
    assert not p.exists()
