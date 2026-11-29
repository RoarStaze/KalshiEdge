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
