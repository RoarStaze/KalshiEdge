"""Read-only V30 shadow inference from locally received weather evidence."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from contextlib import closing
import argparse
import json
import math
import re
import sqlite3


def stamp(value):
    t=datetime.fromisoformat(value.replace('Z','+00:00')) if isinstance(value,str) else value
    if t.utcoffset() is None:
        raise ValueError('NAIVE_SHADOW_TIME')
    return t.astimezone(timezone.utc)


def select_strike(markets,current,asof,target):
    eligible=[]
    for m in markets:
        try:
            strike=m['threshold_f']; close=stamp(m['close_time_utc'])
            if type(strike) in (int,float) and math.isfinite(strike) and asof<close<=target:
                eligible.append(m)
        except (ValueError,KeyError,TypeError,AttributeError):
            continue
    return min(eligible,key=lambda m:(abs(m['threshold_f']-current),m['ticker']),default=None)


def lamp_delta(fields,weights,run,anchor,target):
    if not run<=anchor<target or target-anchor>timedelta(hours=2):
        return None
    if not weights or any(not math.isfinite(w) or w<=0 for w in weights.values()) or abs(sum(weights.values())-1)>1e-5:
        raise ValueError('INVALID_LAMP_WEIGHTS')
    lo=anchor.replace(minute=0,second=0,microsecond=0)
    hi=lo if anchor==lo else lo+timedelta(hours=1)
    if any(set(fields.get(t,{}))!=set(weights) for t in (lo,hi,target)):
        return None
    alpha=(anchor-lo).total_seconds()/3600
    delta=0.
    for sid,w in weights.items():
        a,b,c=(fields[t][sid] for t in (lo,hi,target))
        if any(type(v) not in (int,float) or not math.isfinite(v) or not -129<=v<=140 for v in (a,b,c)):
            return None
        delta+=w*(c-(1-alpha)*a-alpha*b)
    return max(-10.,min(10.,delta))


def admissible_training(rows,asof):
    eligible=sorted((r for r in rows if asof-timedelta(days=8)<=stamp(r['target_utc'])<asof
                     and stamp(r['target_utc'])<=stamp(r['label_received_at'])<=asof),
                    key=lambda r:stamp(r['target_utc']))
    times=[stamp(r['target_utc']) for r in eligible]
    if len(times)!=len(set(times)):
        return []
    start=0
    for i in range(1,len(times)):
        if times[i]-times[i-1]!=timedelta(hours=1):
            start=i
    return eligible[start:]


def baseline(conn,city,cfg,asof,target,lead,*,pack=None):
    from .hourly_nowcast import _load_points,_cases_from_points,_diurnal_delta
    from .hourly_v36_received_index import received_features
    from .hourly_v14 import fit_v14,predict_v14
    points,error=_load_points(conn,city,asof,cfg)
    if error:raise ValueError(error)
    from .hourly_v35_archive_baseline import baseline_entry,merge_diurnal
    entry,archived=baseline_entry(pack,city,cfg,lead,asof)
    if entry is None:
        training=admissible_training(_cases_from_points(points,asof,lead),asof)
        if len(training)<72:raise ValueError('INSUFFICIENT_V14_HISTORY_AND_NO_MATCHING_ARCHIVE_BASELINE')
        params=fit_v14(training);n=len(training);source='LOCAL_CONTIGUOUS';use_diurnal=True
    else:
        params=entry['parameters'];n=entry['train_hours'];source=entry['mode'];use_diurnal=entry.get('use_diurnal',True)
    times=[p[0] for p in points]; ms=int(asof.timestamp()*1000)
    recent=received_features(conn,city,cfg,asof)
    event,current,status=recent['event_ms'],recent['current'],recent['status']
    hours=(target.timestamp()*1000-event)/3600000
    sigma=.8+.85*math.sqrt(hours)+(.3 if status=='degraded' else 0.)
    diurnal=_diurnal_delta(points,times,ms,int(target.timestamp()*1000))
    analogue_source='LOCAL_RECEIPTS'
    if diurnal is None and archived:
        analogue=merge_diurnal(points,archived,asof)
        diurnal=_diurnal_delta(analogue,[p[0] for p in analogue],ms,int(target.timestamp()*1000))
        analogue_source='ARCHIVED_ASSUMED_RECEIPTS'
    if not use_diurnal:
        diurnal=0.
        analogue_source='DISABLED_IN_FITTED_BASELINE'
    if diurnal is None:raise ValueError('MISSING_DIURNAL_FEATURE')
    row=dict(current_index_f=current,baseline_sigma_f=sigma,fast_slope=recent['fast_slope'],slow_slope=recent['slow_slope'],hours_ahead=hours,diurnal_delta_f=diurnal)
    mean,sigma=predict_v14(row,params)
    return dict(current=current,mean=mean,sigma=sigma,asof=asof.isoformat(),target_utc=target.isoformat(),baseline_source=source,analogue_source=analogue_source,use_diurnal=use_diurnal,max_receipt_delay_minutes=recent['max_receipt_delay_minutes']),datetime.fromtimestamp(event/1000,tz=timezone.utc),n


def station_features(conn,city,cfg,row,anchor):
    from .hourly_v19 import read_station_inputs,config_members,station_prediction
    from .hourly_physics import aggregate_index_celsius
    from .hourly_v23_fast import observed_delta
    asof,target=stamp(row['asof']),stamp(row['target_utc'])
    evidence=read_station_inputs(conn,dict(city=city,source_config_version=cfg,asof=row['asof'],target_utc=row['target_utc'],index_payload=json.dumps({'v':row['current']}),sigma_f=row['sigma']),require_fields=False)
    config=evidence['config'];weights,_,_=config_members(config)
    lo=anchor.replace(minute=0,second=0,microsecond=0);hi=lo if lo==anchor else lo+timedelta(hours=1)
    from .hourly_v38_lamp_anchor import complete_cycle
    fields={}
    tables=['weather_hourly_physics_forecasts']
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='weather_hourly_shadow_lamp'").fetchone():
        tables.append('weather_hourly_shadow_lamp')
    for table in tables:
        for valid,run,receipt,index,sha,raw,coord in conn.execute(f'''SELECT target_utc,model_run_at,received_at,index_f,nwp_field_sha256,sampled_station_kelvin_json,coordinate_source FROM {table} WHERE city=? AND model='LAMP' AND config_version=? AND config_sha256=? AND target_utc IN (?,?,?) AND received_at<=? ORDER BY model_run_at DESC,received_at DESC''',(city,cfg,config['config_sha256'],lo.isoformat(),hi.isoformat(),target.isoformat(),asof.isoformat())):
            t,cycle,received=stamp(valid),stamp(run),stamp(receipt)
            if not cycle<=received<=asof or cycle+timedelta(minutes=90)>asof or asof-cycle>timedelta(hours=4,minutes=30) or asof-received>timedelta(hours=3):continue
            if coord!='NOAA_LAMP_ICAO_STATION_PROXY' or not isinstance(sha,str) or not re.fullmatch('[0-9a-f]{64}',sha):raise ValueError('INVALID_LAMP_PROVENANCE')
            values=json.loads(raw)
            if set(values)!=set(weights) or any(type(k) not in (int,float) or not math.isfinite(k) or not 150<=k<=350 for k in values.values()):raise ValueError('INVALID_LAMP_MEMBERS')
            if abs(32+1.8*aggregate_index_celsius(config,{s:k-273.15 for s,k in values.items()})-index)>.001:raise ValueError('LAMP_INDEX_MISMATCH')
            fields.setdefault((cycle,sha),{}).setdefault(t,dict(run=run,received=receipt,kelvin=values))
    selected=complete_cycle(fields,{lo,hi,target},asof)
    if selected is None:raise ValueError('NO_COMPLETE_RECEIVED_LAMP_CYCLE')
    (cycle,sha),valids=selected
    evidence['fields']={'LAMP':valids[target]}
    evidence['observations']={sid:[o for o in values if stamp(o['event'])+timedelta(minutes=10)<=asof] for sid,values in evidence['observations'].items()}
    prediction=station_prediction(evidence)
    prediction['v21_delta_f']=lamp_delta({t:{s:(k-273.15)*1.8+32 for s,k in v['kelvin'].items()} for t,v in valids.items()},weights,cycle,anchor,target)
    if prediction['v21_delta_f'] is None:raise ValueError('NO_SAME_CYCLE_LAMP_ANCHOR')
    prediction['v23_obs_delta_f']=observed_delta(evidence,weights,anchor)
    return prediction


def shadow_city(conn,city,asof,artifact,*,pack=None):
    from .hourly import event_for
    from .hourly_v33_shadow_policy import predict_policy
    event,target=event_for(city,asof)
    minutes=(target-asof).total_seconds()/60
    lead=min((5,15,30,45,60),key=lambda n:abs(n-minutes))
    if not 0<minutes<=60:raise ValueError('UNSUPPORTED_SHADOW_HORIZON')
    from .hourly_v35_archive_baseline import resolve_policy
    policy=resolve_policy(artifact,city,lead)
    policy_source=('FROZEN_V30_BASELINE' if policy['kind']=='V14' else 'FROZEN_V30') if f'{city}:{lead}' in artifact['policies'] else 'V14_ONLY_MISSING_POLICY'
    latest=conn.execute('SELECT config_version FROM weather_hourly_index WHERE city=? AND received_at<=? AND event_ms<=? ORDER BY event_ms DESC LIMIT 1',(city,asof.isoformat(),int(asof.timestamp()*1000))).fetchone()
    if not latest:raise ValueError('NO_RECEIVED_INDEX')
    row,anchor,n=baseline(conn,city,latest[0],asof,target,lead,pack=pack)
    if not row['use_diurnal']:
        # A reduced feature fit has not been evaluated with the V30 correction.
        policy=dict(kind='V14',selection_cutoff=artifact['selection_label_cutoff'])
        policy_source='V14_ONLY_NO_DIURNAL'
    markets=[]
    for ticker,strike,raw in conn.execute('SELECT ticker,threshold_f,metadata FROM weather_hourly_markets WHERE city=? AND event_ticker=? AND target_utc=? AND received_at>=? AND received_at<=?',(city,event,target.isoformat(),(asof-timedelta(minutes=5)).isoformat(),asof.isoformat())):
        m=json.loads(raw)
        if m.get('source')=='KALSHI_WEATHER_INDEX' and m.get('ticker')==ticker and m.get('threshold_f')==strike:
            markets.append(m)
    chosen=select_strike(markets,row['current'],asof,target)
    if chosen is None:raise ValueError('NO_RECENT_VERIFIED_MARKET')
    row['strike']=chosen['threshold_f']
    row['p']=max(1e-8,min(1-1e-8,.5*math.erfc((row['strike']-row['mean'])/(math.sqrt(2)*row['sigma']))))
    pred={} if policy['kind']=='V14' else station_features(conn,city,latest[0],row,anchor)
    p=predict_policy(city,lead,row,pred,policy)
    return dict(city=city,status='SHADOW_PROBABILITY',policy_kind=policy['kind'],policy_source=policy_source,baseline_source=row['baseline_source'],analogue_source=row['analogue_source'],max_receipt_delay_minutes=row['max_receipt_delay_minutes'],ticker=chosen['ticker'],target_utc=row['target_utc'],asof=row['asof'],lead_minutes=lead,actual_lead_minutes=minutes,train_hours=n,current_index_f=row['current'],strike_f=row['strike'],baseline_probability_yes=row['p'],shadow_probability_yes=p,confidence=max(p,1-p),qualified=max(p,1-p)>=.9,live_ready=False,real_orders_enabled=False)


def main():
    from .hourly_v33_shadow_policy import load_policy
    from .hourly_v35_archive_baseline import load_pack
    from .hourly_v37_refresh import CITIES,index_status,refresh_index
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',type=Path,default=Path('data/weather/weatheredge.sqlite3'))
    p.add_argument('--policy',type=Path,default=Path('data/weather/v33-shadow-policy.json'))
    p.add_argument('--baseline-pack',type=Path,default=Path('data/weather/v35-archive-baseline.json'))
    p.add_argument('--refresh',action='store_true',
                   help='Fetch one fresh official live index and market listing batch before read-only inference')
    p.add_argument('--refresh-stations',action='store_true',
                   help='Collect shadow LAMP anchors and constituent METAR, then refresh index and listings')
    a=p.parse_args()
    artifact=load_policy(a.policy)
    pack=load_pack(a.baseline_pack,artifact) if a.baseline_pack.is_file() else None
    refresh=None
    station_refresh=None
    if a.refresh_stations:
        import asyncio
        from .hourly_v38_station_refresh import refresh_station_inputs
        station_refresh=asyncio.run(refresh_station_inputs(a.db))
    if a.refresh or a.refresh_stations:
        import asyncio
        refresh=asyncio.run(refresh_index(a.db))
    asof=datetime.now(timezone.utc)
    inputs={city:index_status(a.db,city,asof) for city in CITIES}
    rows=[]
    try:
        with closing(sqlite3.connect(a.db.resolve().as_uri()+'?mode=ro',uri=True,timeout=3)) as conn:
            conn.execute('PRAGMA query_only=ON')
            for city in CITIES:
                try:
                    rows.append(shadow_city(conn,city,asof,artifact,pack=pack))
                except (ValueError,KeyError,TypeError,OverflowError,sqlite3.Error,AttributeError) as exc:
                    rows.append(dict(city=city,status='UNAVAILABLE',reason=str(exc)[:200]))
    except (sqlite3.Error,OSError) as exc:
        rows=[dict(city=city,status='UNAVAILABLE',reason='INDEX_DATABASE_UNAVAILABLE: '+str(exc)[:160]) for city in CITIES]
    print(json.dumps(dict(mode='V38_SHADOW_DIAGNOSTIC',archive_baseline_loaded=pack is not None,
        database=str(a.db.resolve()),refresh_requested=a.refresh or a.refresh_stations,refresh=refresh,station_refresh=station_refresh,index_inputs=inputs,
        asof=asof.isoformat(),forecasts=rows,live_ready=False,real_orders_enabled=False),indent=2,allow_nan=False))


if __name__=='__main__':
    main()
