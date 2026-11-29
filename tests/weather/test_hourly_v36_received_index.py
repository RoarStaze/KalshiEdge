from datetime import datetime,timedelta,timezone
import sqlite3,json
import pytest
from kalshi_edge.weather.hourly_v36_received_index import received_features
T=datetime(2026,11,29,5,47,tzinfo=timezone.utc)
def db():
    c=sqlite3.connect(':memory:')
    c.execute('CREATE TABLE weather_hourly_index(city,event_ms,received_at,temp_f,status,config_version,source_sha,payload)')
    return c

def add(c,age,temp,receipt_age=0,cfg='a',basis=None):
    ms=int((T-timedelta(minutes=age)).timestamp()*1000)
    raw=dict(t=ms,v=temp,status='normal',contributors=3)
    if basis:raw['receipt_basis']=basis
    c.execute('INSERT INTO weather_hourly_index VALUES(?,?,?,?,?,?,?,?)',('chicago',ms,(T-timedelta(minutes=receipt_age)).isoformat(),temp,'normal',cfg,'a'*64,json.dumps(raw)))

def test_recent_batch_receipts_support_current_trend():
    c=db();add(c,2,50.);add(c,12,49.5);add(c,32,48.5)
    f=received_features(c,'chicago','a',T)
    assert f['current']==50. and f['fast_slope']==pytest.approx(3.) and f['slow_slope']==pytest.approx(3.)
    assert f['max_receipt_delay_minutes']==32.

def test_future_wrong_config_and_backfill_cannot_supply_slope():
    c=db();add(c,2,50.);add(c,12,49.5,receipt_age=-1);add(c,32,48.5,cfg='b');add(c,34,48.,basis='backfill')
    with pytest.raises(ValueError,match='MISSING_FAST_INDEX_SLOPE'):
        received_features(c,'chicago','a',T)

def test_stale_current_and_missing_slow_are_explicit():
    c=db();add(c,11,50.);add(c,21,49.5);add(c,41,48.5)
    with pytest.raises(ValueError,match='STALE_CURRENT_INDEX'):received_features(c,'chicago','a',T)
    c=db();add(c,2,50.);add(c,12,49.5)
    with pytest.raises(ValueError,match='MISSING_SLOW_INDEX_SLOPE'):received_features(c,'chicago','a',T)

def test_corrupted_payload_is_rejected():
    c=db();add(c,2,50.);add(c,12,49.5);add(c,32,48.5)
    c.execute('UPDATE weather_hourly_index SET temp_f=99 WHERE temp_f=49.5')
    with pytest.raises(ValueError,match='INVALID_RECEIVED_INDEX'):received_features(c,'chicago','a',T)


def test_short_horizon_fit_can_explicitly_disable_diurnal_feature():
    from kalshi_edge.weather.hourly_v14 import fit_v14,predict_v14
    rows=[]
    for i in range(97):
        fast=float(i%7-3)
        rows.append(dict(current_index_f=50.,baseline_sigma_f=1.,fast_slope=fast,
                         slow_slope=fast/2,hours_ahead=.25,diurnal_delta_f=.05,
                         observed_index_f=50.+.2*fast))
    with pytest.raises(ValueError,match='INSUFFICIENT_DIURNAL_DIVERSITY'):
        fit_v14(rows)
    params=fit_v14(rows,use_diurnal=False)
    assert params['v13']['diurnal_gain']==0.
    assert predict_v14(dict(rows[0],diurnal_delta_f=0.),params)==predict_v14(dict(rows[0],diurnal_delta_f=6.),params)
    assert predict_v14(dict(rows[0],diurnal_delta_f=0.),params)[1]>0.
