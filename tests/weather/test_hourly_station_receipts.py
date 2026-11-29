from datetime import datetime, timezone
import sqlite3
from kalshi_edge.weather.hourly_station_receipts import parse_metars, store, features, report

T=1795900000
def obs(t,temp=10,station='KORD'):
    return dict(icaoId=station,obsTime=t,temp=temp,rawOb='METAR '+station,wdir=270,wspd=10)

def test_causal_receipt_and_revision():
    with sqlite3.connect(':memory:') as db:
        store(db,parse_metars([obs(T-1800,8),obs(T-600,10)],{'KORD'},T),T)
        store(db,parse_metars([obs(T-600,20),obs(T-60,11)],{'KORD'},T+120),T+120)
        before=features(db,'KORD',T)
        assert before['temp_f']==50
        assert before['trend_f_per_hour']==10.8
        assert features(db,'KORD',T+60)==before | {'age_seconds':660}
        assert features(db,'KORD',T+120)['temp_f']==51.8
        assert report(db)['stations']['KORD']['reports']==3
        assert report(db)['stations']['KORD']['revisions']==1

def test_invalid_future_unknown_and_missing():
    assert parse_metars([obs(T+1),obs(T,station='KXXX'),obs(T,float('nan'))],{'KORD'},T)==[]
    with sqlite3.connect(':memory:') as db:
        store(db,parse_metars([obs(T-7200)],{'KORD'},T),T)
        assert features(db,'KORD',T) is None


def test_shadow_is_causal_and_paired():
    from kalshi_edge.weather.hourly_station_receipts import shadow_once, shadow_report
    from datetime import timedelta
    target=(T//3600+1)*3600
    asof=target-1800
    def iso(s):return datetime.fromtimestamp(s,timezone.utc).isoformat()
    with sqlite3.connect(':memory:') as db:
        db.execute('CREATE TABLE weather_hourly_index(city,event_ms,received_at,temp_f,status,config_version)')
        db.executemany('INSERT INTO weather_hourly_index VALUES(?,?,?,?,?,?)',[
          ('chicago',(asof-1800)*1000,iso(asof-1800),48.,'normal','a'),
          ('chicago',asof*1000,iso(asof),50.,'normal','a'),
          ('chicago',target*1000,iso(target+60),54.,'normal','a')])
        f=dict(weighted_trend_f_per_hour=8.,trend_disagreement_f_per_hour=1.)
        assert shadow_once(db,'chicago','a',asof,f) is True
        assert shadow_once(db,'chicago','a',asof+1,f) is False
        assert shadow_report(db,asof)['resolved']==0
        m=shadow_report(db,target+60)
        assert m['resolved']==1 and m['baseline_mae_f']==2.
        assert m['station_mae_f']==1.
