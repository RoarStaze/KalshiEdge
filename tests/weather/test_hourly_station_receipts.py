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

def test_fresh_station_trend_decays_without_rewriting_existing_shadow():
    from kalshi_edge.weather.hourly_station_receipts import city_features, shadow_once, shadow_report
    target=(T//3600+1)*3600
    asof=target-1800
    def iso(s):return datetime.fromtimestamp(s,timezone.utc).isoformat()
    with sqlite3.connect(':memory:') as db:
        store(db,parse_metars([obs(asof-4200,5),obs(asof-600,10)],{'KORD'},asof),asof)
        cfg=dict(published_at_ms=(asof-1)*1000,stations=[dict(station_id='KORD1M',weight=1.)])
        fresh=city_features(db,cfg,asof)
        assert fresh['fresh_trend_weight']==1.
        assert city_features(db,cfg,asof+1200)['fresh_trend_weight']==.5
        assert city_features(db,cfg,asof+2100)['fresh_trend_weight']==0.
        db.execute('CREATE TABLE weather_hourly_index(city,event_ms,received_at,temp_f,status,config_version)')
        db.executemany('INSERT INTO weather_hourly_index VALUES(?,?,?,?,?,?)',[
          ('chicago',(asof-1800)*1000,iso(asof-1800),48.,'normal','a'),
          ('chicago',asof*1000,iso(asof),50.,'normal','a'),
          ('chicago',target*1000,iso(target+60),53.,'normal','a')])
        assert shadow_once(db,'chicago','a',asof,fresh)
        assert not shadow_once(db,'chicago','a',asof+1,dict(fresh,fresh_trend_weight=0.))
        m=shadow_report(db,target+60)
        assert m['unique_city_hours']==1
        assert m['freshness_v1']['resolved']==1
        assert m['freshness_v1']['station_mae_f']==0.
        assert m['freshness_v1']['baseline_mae_f']==1.
        assert m['horizon_v1']['saved']==1
        assert m['horizon_v1']['resolved']==1
        assert m['horizon_v1']['index_mae_f']==1.
        assert m['horizon_v1']['horizon_mae_f']==0.
        assert m['horizon_v1']['status']=='INSUFFICIENT_EVIDENCE'
        assert m['horizon_v1']['live_promotion_allowed'] is False
        raw=db.execute('SELECT features FROM weather_station_shadow').fetchone()[0]
        import json
        old=json.loads(raw)
        old.pop('horizon_v1')
        db.execute('UPDATE weather_station_shadow SET features=?',(json.dumps(old),))
        legacy=shadow_report(db,target+60)
        assert legacy['freshness_v1']['resolved']==1
        assert legacy['horizon_v1']['resolved']==0


def test_independent_index_can_forecast_and_resolve_without_dashboard():
    from kalshi_edge.weather.hourly_station_receipts import store_research_index, shadow_once, shadow_report
    target=(T//3600+1)*3600
    asof=target-1800
    def point(t,v):
        return dict(event_ms=t*1000,temp_f=v,status='normal',config_version='a')
    with sqlite3.connect(':memory:') as db:
        store_research_index(db,'chicago',[point(asof-1800,48.),point(asof-360,50.)],asof)
        signal=dict(weighted_trend_f_per_hour=4.,fresh_trend_weight=1.,fresh_weighted_trend_f_per_hour=4.)
        assert shadow_once(db,'chicago','a',asof,signal,index_source='research')
        assert shadow_report(db,asof)['resolved']==0
        store_research_index(db,'chicago',[point(target,54.)],target+360)
        assert shadow_report(db,target+359)['resolved']==0
        assert shadow_report(db,target+360)['freshness_v1']['resolved']==1
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='weather_hourly_index'").fetchone()
        assert store_research_index(db,'chicago',[point(target,99.)],target+420)==0

def test_shadow_report_explains_unresolved_exact_labels():
    from kalshi_edge.weather.hourly_station_receipts import store_research_index, shadow_once, shadow_report
    target=(T//3600+1)*3600
    asof=target-1800
    def point(t,v,status='normal',cfg='a'):
        return dict(event_ms=t*1000,temp_f=v,status=status,config_version=cfg)
    with sqlite3.connect(':memory:') as db:
        for city in ('chicago','nyc','miami'):
            store_research_index(db,city,[point(asof-1800,48.),point(asof-360,50.)],asof)
            signal=dict(weighted_trend_f_per_hour=4.,fresh_trend_weight=1.,fresh_weighted_trend_f_per_hour=4.)
            assert shadow_once(db,city,'a',asof,signal,index_source='research')
        store_research_index(db,'chicago',[point(target-60,52.),point(target+60,53.)],target+420)
        store_research_index(db,'nyc',[point(target,54.,'degraded')],target+420)
        store_research_index(db,'miami',[point(target,54.,cfg='b')],target+420)
        m=shadow_report(db,target+421)
        assert m['resolved']==0
        assert m['unresolved_reasons']=={'MISSING_EXACT_TARGET':1,'NON_NORMAL_TARGET':1,'CONFIG_MISMATCH':1}
        assert len(m['unresolved_targets'])==3
