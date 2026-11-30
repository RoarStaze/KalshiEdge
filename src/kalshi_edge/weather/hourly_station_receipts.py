"""Prospective METAR receipt journal and causal station features (research only).

METARs are airport proxy observations, not Kalshi's proprietary 1M feed.
Local receipt is the time the HTTP response completed, not source publication.
"""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import argparse
import hashlib
import json
import math
import sqlite3
import time
from statistics import median
from .hourly_station_horizon import horizon_candidate, paired_comparison

AWC='https://aviationweather.gov/api/data/metar'
TABLE='weather_station_receipts'
SOURCE='AWC_METAR_AIRPORT_PROXY'
INDEX_TABLES={'dashboard':'weather_hourly_index','research':'weather_station_index_research'}


def _number(v,lo,hi):
    return type(v) in (int,float) and math.isfinite(v) and lo<=v<=hi


def parse_metars(payload,stations,received):
    if not isinstance(payload,list) or len(payload)>10000:raise ValueError('INVALID_METAR_PAYLOAD')
    rows=[]
    for r in payload:
        if not isinstance(r,dict):continue
        s,t,c=r.get('icaoId'),r.get('obsTime'),r.get('temp')
        if s not in stations or type(t) is not int or not received-10800<=t<=received or not _number(c,-90,60):continue
        wind=r.get('wdir');speed=r.get('wspd')
        raw=json.dumps(r,sort_keys=True,separators=(',',':'),allow_nan=False) if all(not isinstance(v,float) or math.isfinite(v) for v in r.values()) else None
        if raw is None:continue
        rows.append((s,t,round(c*1.8+32,4),wind if _number(wind,0,360) else None,
                     speed if _number(speed,0,200) else None,hashlib.sha256(raw.encode()).hexdigest(),raw))
    return rows


def init(db):
    db.execute(f'''CREATE TABLE IF NOT EXISTS {TABLE}(
        station TEXT NOT NULL,event_s INTEGER NOT NULL,received_s INTEGER NOT NULL,
        temp_f REAL NOT NULL,wind_deg REAL,wind_kt REAL,sha TEXT NOT NULL,raw TEXT NOT NULL,
        PRIMARY KEY(station,event_s,sha))''')
    db.execute(f'CREATE INDEX IF NOT EXISTS station_receipt_lookup ON {TABLE}(station,event_s,received_s)')


def store(db,rows,received):
    init(db)
    if any(r[1]>received for r in rows):raise ValueError('FUTURE_STATION_OBSERVATION')
    db.executemany(f'INSERT OR IGNORE INTO {TABLE} VALUES(?,?,?,?,?,?,?,?)',
                   [(s,t,received,v,w,k,sha,raw) for s,t,v,w,k,sha,raw in rows])
    db.commit()


def features(db,station,asof):
    init(db)
    rows=db.execute(f'''SELECT event_s,received_s,temp_f,wind_deg,wind_kt,sha FROM {TABLE}
        WHERE station=? AND received_s<=? AND event_s<=? AND event_s>=?
        ORDER BY event_s DESC,received_s DESC,sha DESC''',(station,asof,asof,asof-10800)).fetchall()
    by={}
    for row in rows:by.setdefault(row[0],row)
    seq=list(by.values())
    if not seq or asof-seq[0][0]>5400:return None
    t,receipt,v,w,k,_=seq[0]
    prior=next((r for r in seq[1:] if 600<=t-r[0]<=5400),None)
    slope=round((v-prior[2])*3600/(t-prior[0]),6) if prior else None
    return dict(temp_f=v,age_seconds=asof-t,first_seen_delay_seconds=receipt-t,
                trend_f_per_hour=slope,wind_deg=w,wind_kt=k)


def city_features(db,config,asof):
    """Require published configuration and sufficient constituent coverage."""
    if config['published_at_ms']>asof*1000:return None
    total=0.;trends=[];available=[];fresh=[]
    for m in config['stations']:
        f=features(db,m['station_id'][:-2],asof)
        if f is None:continue
        w=m['weight'];total+=w;available.append((w,f))
        if f['trend_f_per_hour'] is not None:
            trends.append((w,f['trend_f_per_hour']))
            # Fixed prospective rule: full influence through 15m, zero by 45m.
            factor=max(0.,min(1.,(2700-f['age_seconds'])/1800))
            fresh.append((w*factor,f['trend_f_per_hour']))
    trend_weight=sum(w for w,v in trends)
    if total<.75 or trend_weight<.75:return None
    avg=sum(w*v for w,v in trends)/trend_weight
    spread=math.sqrt(sum(w*(v-avg)**2 for w,v in trends)/trend_weight)
    fw=min(1.,sum(w for w,v in fresh))
    fs=sum(w*v for w,v in fresh)/sum(w for w,v in fresh) if fw>0 else None
    return dict(fresh_trend_weight=fw,fresh_weighted_trend_f_per_hour=fs,
                coverage_weight=total,trend_coverage_weight=trend_weight,
                weighted_trend_f_per_hour=avg,trend_disagreement_f_per_hour=spread,
                weighted_age_seconds=sum(w*f['age_seconds'] for w,f in available)/total,
                station_count=len(available),source=SOURCE)


def _iso(s):return datetime.fromtimestamp(s,timezone.utc).isoformat()


def _exists(db,table):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone())


def store_research_index(db,city,rows,received,source_sha=None):
    """Store first observed canonical index values in an isolated research table."""
    db.execute("""CREATE TABLE IF NOT EXISTS weather_station_index_research(
        city TEXT NOT NULL,event_ms INTEGER NOT NULL,received_at TEXT NOT NULL,
        temp_f REAL NOT NULL,status TEXT NOT NULL,config_version TEXT NOT NULL,
        source_sha TEXT, payload TEXT NOT NULL,PRIMARY KEY(city,event_ms))""")
    values=[]
    for row in rows:
        if type(row['event_ms']) is not int or row['event_ms']>received*1000:raise ValueError('FUTURE_INDEX_OBSERVATION')
        if not _number(row['temp_f'],-130,160) or row['status'] not in ('normal','degraded'):raise ValueError('INVALID_INDEX_OBSERVATION')
        values.append((city,row['event_ms'],_iso(received),row['temp_f'],row['status'],row['config_version'],source_sha,json.dumps(row.get('raw',row),sort_keys=True,allow_nan=False)))
    before=db.total_changes
    db.executemany('INSERT OR IGNORE INTO weather_station_index_research VALUES(?,?,?,?,?,?,?,?)',values)
    db.commit()
    return db.total_changes-before


def collect_research_index(db,client,cities):
    import httpx
    from .hourly import API, MAX_SIZE, parse_index
    result={}
    for city in cities:
        try:
            res=client.get(f'{API}/live_data/weather/{city}',params={'last_sec':7200})
            received=datetime.now(timezone.utc)
            res.raise_for_status()
            if len(res.content)>MAX_SIZE:raise ValueError('OVERSIZED_INDEX_RESPONSE')
            rows=parse_index(res.json(),city,received)
            inserted=store_research_index(db,city,rows,received.timestamp(),hashlib.sha256(res.content).hexdigest())
            result[city]=dict(state='READY' if rows else 'NO_VALID_POINTS',inserted=inserted,
                latest_age_seconds=round(received.timestamp()-max(p['event_ms'] for p in rows)/1000,1) if rows else None)
        except (httpx.HTTPError,ValueError,KeyError,TypeError,OverflowError) as exc:
            result[city]=dict(state='UNAVAILABLE',reason=str(exc)[:200])
    return result


def shadow_once(db,city,config,asof,station,*,index_source='dashboard',diagnostics=None):
    """Freeze a paired temperature nowcast at a scheduled decision checkpoint."""
    table=INDEX_TABLES[index_source]
    def skip(reason):
        if diagnostics is not None:diagnostics[city]=reason
        return False
    if station is None:return skip('NO_STATION_SIGNAL')
    if not _exists(db,table):return skip('NO_INDEX_TABLE')
    target=(asof//3600+1)*3600
    lead=next((m for m in (60,45,30,15,5) if 0<=asof-(target-m*60)<120),None)
    if lead is None:return skip('OUTSIDE_CHECKPOINT')
    seq=db.execute(f"""SELECT event_ms,temp_f FROM {table}
        WHERE city=? AND config_version=? AND status='normal' AND received_at<=?
        AND event_ms<=? AND event_ms>=? ORDER BY event_ms DESC""",
        (city,config,_iso(asof),asof*1000,(asof-5400)*1000)).fetchall()
    if not seq:return skip('NO_CAUSAL_INDEX_ROWS')
    if asof-seq[0][0]/1000>1200:return skip('STALE_INDEX')
    event,current=seq[0]
    prior=next((r for r in seq[1:] if 1200000<=event-r[0]<=3600000),None)
    if prior is None:return skip('INSUFFICIENT_INDEX_HISTORY')
    slope=max(-8.,min(8.,(current-prior[1])*3600000/(event-prior[0])))
    station_slope=max(-8.,min(8.,station['weighted_trend_f_per_hour']))
    horizon=(target-event/1000)/3600
    baseline=current+slope*horizon
    candidate=current+(.5*slope+.5*station_slope)*horizon
    evidence=dict(station,index_source=index_source)
    fw=station.get('fresh_trend_weight');fs=station.get('fresh_weighted_trend_f_per_hour')
    if _number(fw,0,1) and (fw==0 or _number(fs,-100,100)):
        adjusted=baseline if fw==0 else current+(slope+.5*fw*(max(-8.,min(8.,fs))-slope))*horizon
        evidence['freshness_v1']=dict(candidate_f=adjusted,station_blend_weight=.5*fw)
        hv,hw=horizon_candidate(lead,baseline,adjusted,.5*fw)
        evidence['horizon_v1']=dict(candidate_f=hv,station_blend_weight=hw)
    db.execute("""CREATE TABLE IF NOT EXISTS weather_station_shadow(
        city TEXT,target_s INTEGER,lead INTEGER,asof_s INTEGER,config TEXT,
        baseline_f REAL,candidate_f REAL,features TEXT,
        PRIMARY KEY(city,target_s,lead))""")
    cur=db.execute('INSERT OR IGNORE INTO weather_station_shadow VALUES(?,?,?,?,?,?,?,?)',
                   (city,target,lead,asof,config,baseline,candidate,json.dumps(evidence,sort_keys=True,allow_nan=False)))
    db.commit()
    if diagnostics is not None:diagnostics[city]='SAVED' if cur.rowcount==1 else 'ALREADY_FROZEN'
    return cur.rowcount==1


def _paired_summary(rows):
    if not rows:return dict(resolved=0,unique_city_hours=0,baseline_mae_f=None,station_mae_f=None,balanced_baseline_mae_f=None,balanced_station_mae_f=None)
    clusters={}
    for city,target,lead,b,c in rows:clusters.setdefault((city,target),[]).append((b,c))
    balanced=[(sum(b for b,c in v)/len(v),sum(c for b,c in v)/len(v)) for v in clusters.values()]
    return dict(resolved=len(rows),unique_city_hours=len(clusters),
                baseline_mae_f=sum(r[3] for r in rows)/len(rows),
                station_mae_f=sum(r[4] for r in rows)/len(rows),
                balanced_baseline_mae_f=sum(b for b,c in balanced)/len(balanced),
                balanced_station_mae_f=sum(c for b,c in balanced)/len(balanced))


def _target_label(db,table,city,target,config,asof):
    if target>asof:return None,'TARGET_IN_FUTURE',None
    if table is None or not _exists(db,table):return None,'MISSING_INDEX_TABLE',None
    row=db.execute(f"""SELECT temp_f,status,config_version,received_at FROM {table}
        WHERE city=? AND event_ms=?""",(city,target*1000)).fetchone()
    if row is None:
        latest=db.execute(f"SELECT MAX(event_ms) FROM {table} WHERE city=? AND received_at<=?",(city,_iso(asof))).fetchone()[0]
        reason='AWAITING_TARGET' if latest is None or latest<target*1000 else 'MISSING_EXACT_TARGET'
        return None,reason,dict(latest_event_utc=_iso(latest/1000) if latest is not None else None)
    value,status,observed_config,receipt=row
    detail=dict(observed_status=status,observed_config=observed_config,received_at=receipt)
    if observed_config!=config:return None,'CONFIG_MISMATCH',detail
    if status!='normal':return None,'NON_NORMAL_TARGET',detail
    try:
        received=datetime.fromisoformat(receipt.replace('Z','+00:00'))
        if received.tzinfo is None:return None,'INVALID_RECEIPT',detail
        stamp=received.timestamp()
    except (ValueError,TypeError,AttributeError,OverflowError):
        return None,'INVALID_RECEIPT',detail
    if stamp<target:return None,'RECEIPT_BEFORE_TARGET',detail
    if stamp>asof:return None,'AWAITING_RECEIPT',detail
    if not _number(value,-130,160):return None,'INVALID_TARGET_VALUE',detail
    return value,None,detail


def shadow_report(db,asof):
    out=dict(saved=0,**_paired_summary([]),freshness_v1=dict(saved=0,**_paired_summary([])),by_lead={},by_station_age={},unresolved_reasons={},unresolved_targets=[],
             horizon_v1=dict(saved=0,**paired_comparison([])))
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='weather_station_shadow'").fetchone():return out
    errors=[];fresh=[];ages={};fresh_saved=0;horizon=[];horizon_saved=0
    for city,target,lead,when,cfg,b,c,raw in db.execute('SELECT city,target_s,lead,asof_s,config,baseline_f,candidate_f,features FROM weather_station_shadow WHERE asof_s<=?',(asof,)):
        out['saved']+=1
        evidence=json.loads(raw);variant=evidence.get('freshness_v1')
        q=variant.get('candidate_f') if isinstance(variant,dict) else None
        valid=_number(q,-150,180)
        if valid:fresh_saved+=1
        hv=evidence.get('horizon_v1')
        h=hv.get('candidate_f') if isinstance(hv,dict) else None
        hvalid=valid and _number(h,-150,180)
        if hvalid:horizon_saved+=1
        source=evidence.get('index_source','dashboard')
        table=INDEX_TABLES.get(source)
        label,reason,detail=_target_label(db,table,city,target,cfg,asof)
        if reason is not None:
            out['unresolved_reasons'][reason]=out['unresolved_reasons'].get(reason,0)+1
            if reason!='TARGET_IN_FUTURE' and len(out['unresolved_targets'])<100:
                out['unresolved_targets'].append(dict(city=city,target_utc=_iso(target),lead=lead,
                    source=source,expected_config=cfg,reason=reason,detail=detail))
            continue
        row=(city,target,lead,abs(b-label),abs(c-label));errors.append(row)
        age=evidence.get('weighted_age_seconds')
        band='unknown' if not _number(age,0,10800) else '0-15m' if age<=900 else '15-30m' if age<=1800 else '30-45m' if age<=2700 else '45m+'
        ages.setdefault(band,[]).append(row)
        if valid:fresh.append((city,target,lead,abs(b-label),abs(q-label)))
        if hvalid:horizon.append((city,target,lead,abs(b-label),abs(c-label),abs(q-label),abs(h-label)))
    out.update(_paired_summary(errors))
    out['freshness_v1']=dict(saved=fresh_saved,**_paired_summary(fresh))
    out['horizon_v1']=dict(saved=horizon_saved,**paired_comparison(horizon))
    out['by_lead']={str(lead):_paired_summary([r for r in errors if r[2]==lead]) for lead in sorted({r[2] for r in errors})}
    out['by_station_age']={band:_paired_summary(rows) for band,rows in ages.items()}
    return out


def _latencies(values):
    values=sorted(values)
    if not values:return None
    return dict(count=len(values),median_seconds=median(values),
                p90_seconds=values[math.ceil(.9*len(values))-1],max_seconds=values[-1])


def report(db):
    init(db)
    out={}
    for (s,) in db.execute(f'SELECT DISTINCT station FROM {TABLE} ORDER BY station'):
        rows=db.execute(f'SELECT event_s,MIN(received_s),COUNT(*) FROM {TABLE} WHERE station=? GROUP BY event_s',(s,)).fetchall()
        out[s]=dict(reports=len(rows),revisions=sum(n-1 for _,_,n in rows),
                    observation_to_local_receipt=_latencies([r-t for t,r,_ in rows]))
    index={}
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='weather_hourly_index'").fetchone():
        for (city,) in db.execute('SELECT DISTINCT city FROM weather_hourly_index'):
            vals=[]
            for event,received in db.execute('SELECT event_ms,received_at FROM weather_hourly_index WHERE city=?',(city,)):
                try:
                    stamp=datetime.fromisoformat(received.replace('Z','+00:00'))
                    if stamp.utcoffset() is None:continue
                    delay=stamp.timestamp()-event/1000
                    if delay>=0:vals.append(delay)
                except (ValueError,TypeError):continue
            index[city]=_latencies(vals)
    research={}
    if _exists(db,INDEX_TABLES['research']):
        for city,n,event in db.execute('SELECT city,COUNT(*),MAX(event_ms) FROM weather_station_index_research GROUP BY city'):
            research[city]=dict(count=n,latest_event_utc=_iso(event/1000),latest_age_seconds=max(0,time.time()-event/1000))
    return dict(source=SOURCE,stations=out,index_existing_journal=index,index_research_journal=research,
                shadow_temperature_audit=shadow_report(db,int(time.time())),
                publication_time_verified=False,initial_fetch_included=True,
                eligible_for_live_promotion=False,real_orders_enabled=False)


def run(path,duration,interval):
    import httpx
    from .hourly_physics import API,parse_calibrations,select_calibration
    from .hourly import CITIES
    from datetime import timedelta
    path.parent.mkdir(parents=True,exist_ok=True)
    end=time.monotonic()+duration*60;configs={};refresh=0
    with closing(sqlite3.connect(path,timeout=10)) as db,httpx.Client(timeout=20,follow_redirects=False,headers={'User-Agent':'KalshiEdge-Station-Research/1.0'}) as client:
        init(db)
        while True:
            index_status=collect_research_index(db,client,CITIES)
            try:
                now=datetime.now(timezone.utc)
                if time.monotonic()>=refresh:
                    next_configs={}
                    for city in CITIES:
                        res=client.get(f'{API}/live_data/weather/{city}/calibrations');res.raise_for_status()
                        if len(res.content)>3_000_000:raise ValueError('OVERSIZED_CONFIG')
                        next_configs[city]=parse_calibrations(res.json(),city)
                    configs=next_configs;refresh=time.monotonic()+900
                now=datetime.now(timezone.utc)
                target=now.replace(minute=0,second=0,microsecond=0)+timedelta(hours=1)
                active={city:select_calibration(tl,target,now) for city,tl in configs.items()}
                active={city:c for city,c in active.items() if c is not None}
                stations={m['station_id'][:-2] for c in active.values() for m in c['stations']}
                if not stations:raise ValueError('NO_ACTIVE_STATIONS')
                res=client.get(AWC,params={'ids':','.join(sorted(stations)),'format':'json','hours':2})
                res.raise_for_status();receipt=int(time.time())
                if len(res.content)>3_000_000:raise ValueError('OVERSIZED_METAR_RESPONSE')
                rows=parse_metars(res.json() if res.status_code!=204 else [],stations,receipt)
                store(db,rows,receipt)
                diagnostics={}
                decision=time.time()
                signals={c:city_features(db,cfg,decision) for c,cfg in active.items()}
                saved=sum(shadow_once(db,c,cfg['version'],decision,signals[c],index_source='research',diagnostics=diagnostics) for c,cfg in active.items())
                print(json.dumps(dict(shadow_saved=saved,received_utc=datetime.fromtimestamp(receipt,timezone.utc).isoformat(),
                     reports_in_response=len(rows),cities=signals,index_status=index_status,shadow_status=diagnostics)),flush=True)
            except (httpx.HTTPError,ValueError,KeyError,TypeError,OverflowError) as exc:
                print(json.dumps(dict(state='SOURCE_UNAVAILABLE',reason=str(exc)[:200],index_status=index_status)),flush=True)
            if time.monotonic()>=end:break
            time.sleep(min(interval,max(0,end-time.monotonic())))
        return report(db)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',type=Path,default=Path('data/weather/weatheredge.sqlite3'))
    p.add_argument('--duration-minutes',type=int,default=0)
    p.add_argument('--interval-seconds',type=int,default=60)
    p.add_argument('--report',action='store_true')
    p.add_argument('--comparison',action='store_true',help='Read saved forecasts only; compact four-model paired report')
    a=p.parse_args()
    if not 0<=a.duration_minutes<=1440 or a.interval_seconds<60:p.error('invalid duration or polling interval')
    if a.comparison:
        if not a.db.is_file():p.error('database not found')
        with closing(sqlite3.connect(a.db.resolve().as_uri()+'?mode=ro',uri=True,timeout=10)) as db:
            audit=shadow_report(db,time.time())
        out=dict(mode='TEMPERATURE_RESEARCH_ONLY',comparison=audit['horizon_v1'],
                 previous_freshness=audit['freshness_v1'],unresolved_reasons=audit['unresolved_reasons'])
    elif a.report:
        if not a.db.is_file():p.error('database not found')
        with closing(sqlite3.connect(a.db,timeout=10)) as db:out=report(db)
    else:out=run(a.db,a.duration_minutes,a.interval_seconds)
    print(json.dumps(out,indent=2,allow_nan=False))


if __name__=='__main__':main()
