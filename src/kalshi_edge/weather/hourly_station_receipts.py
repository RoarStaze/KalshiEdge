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

AWC='https://aviationweather.gov/api/data/metar'
TABLE='weather_station_receipts'
SOURCE='AWC_METAR_AIRPORT_PROXY'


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


def shadow_once(db,city,config,asof,station):
    """Freeze a paired temperature nowcast at a scheduled decision checkpoint."""
    if station is None or not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='weather_hourly_index'").fetchone():return False
    target=(asof//3600+1)*3600
    lead=next((m for m in (60,45,30,15,5) if 0<=asof-(target-m*60)<120),None)
    if lead is None:return False
    seq=db.execute("""SELECT event_ms,temp_f FROM weather_hourly_index
        WHERE city=? AND config_version=? AND status='normal' AND received_at<=?
        AND event_ms<=? AND event_ms>=? ORDER BY event_ms DESC""",
        (city,config,_iso(asof),asof*1000,(asof-5400)*1000)).fetchall()
    if not seq or asof-seq[0][0]/1000>1200:return False
    event,current=seq[0]
    prior=next((r for r in seq[1:] if 1200000<=event-r[0]<=3600000),None)
    if prior is None:return False
    slope=max(-8.,min(8.,(current-prior[1])*3600000/(event-prior[0])))
    station_slope=max(-8.,min(8.,station['weighted_trend_f_per_hour']))
    horizon=(target-event/1000)/3600
    baseline=current+slope*horizon
    candidate=current+(.5*slope+.5*station_slope)*horizon
    evidence=dict(station)
    fw=station.get('fresh_trend_weight');fs=station.get('fresh_weighted_trend_f_per_hour')
    if _number(fw,0,1) and (fw==0 or _number(fs,-100,100)):
        adjusted=baseline if fw==0 else current+(slope+.5*fw*(max(-8.,min(8.,fs))-slope))*horizon
        evidence['freshness_v1']=dict(candidate_f=adjusted,station_blend_weight=.5*fw)
    db.execute("""CREATE TABLE IF NOT EXISTS weather_station_shadow(
        city TEXT,target_s INTEGER,lead INTEGER,asof_s INTEGER,config TEXT,
        baseline_f REAL,candidate_f REAL,features TEXT,
        PRIMARY KEY(city,target_s,lead))""")
    cur=db.execute('INSERT OR IGNORE INTO weather_station_shadow VALUES(?,?,?,?,?,?,?,?)',
                   (city,target,lead,asof,config,baseline,candidate,json.dumps(evidence,sort_keys=True,allow_nan=False)))
    db.commit()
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


def shadow_report(db,asof):
    out=dict(saved=0,**_paired_summary([]),freshness_v1=dict(saved=0,**_paired_summary([])),by_lead={},by_station_age={})
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='weather_station_shadow'").fetchone():return out
    errors=[];fresh=[];ages={};fresh_saved=0
    for city,target,lead,when,cfg,b,c,raw in db.execute('SELECT city,target_s,lead,asof_s,config,baseline_f,candidate_f,features FROM weather_station_shadow WHERE asof_s<=?',(asof,)):
        out['saved']+=1
        evidence=json.loads(raw);variant=evidence.get('freshness_v1')
        q=variant.get('candidate_f') if isinstance(variant,dict) else None
        valid=_number(q,-150,180)
        if valid:fresh_saved+=1
        if target>asof:continue
        label=db.execute("""SELECT temp_f FROM weather_hourly_index WHERE city=? AND event_ms=?
            AND config_version=? AND status='normal' AND received_at>=? AND received_at<=?""",
            (city,target*1000,cfg,_iso(target),_iso(asof))).fetchone()
        if label is None:continue
        row=(city,target,lead,abs(b-label[0]),abs(c-label[0]));errors.append(row)
        age=evidence.get('weighted_age_seconds')
        band='unknown' if not _number(age,0,10800) else '0-15m' if age<=900 else '15-30m' if age<=1800 else '30-45m' if age<=2700 else '45m+'
        ages.setdefault(band,[]).append(row)
        if valid:fresh.append((city,target,lead,abs(b-label[0]),abs(q-label[0])))
    out.update(_paired_summary(errors))
    out['freshness_v1']=dict(saved=fresh_saved,**_paired_summary(fresh))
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
    return dict(source=SOURCE,stations=out,index_existing_journal=index,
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
                signals={c:city_features(db,cfg,receipt) for c,cfg in active.items()}
                saved=sum(shadow_once(db,c,cfg['version'],receipt,signals[c]) for c,cfg in active.items())
                print(json.dumps(dict(shadow_saved=saved,received_utc=datetime.fromtimestamp(receipt,timezone.utc).isoformat(),
                     reports_in_response=len(rows),cities=signals)),flush=True)
            except (httpx.HTTPError,ValueError,KeyError,TypeError,OverflowError) as exc:
                print(json.dumps(dict(state='SOURCE_UNAVAILABLE',reason=str(exc)[:200])),flush=True)
            if time.monotonic()>=end:break
            time.sleep(min(interval,max(0,end-time.monotonic())))
        return report(db)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',type=Path,default=Path('data/weather/weatheredge.sqlite3'))
    p.add_argument('--duration-minutes',type=int,default=0)
    p.add_argument('--interval-seconds',type=int,default=60)
    p.add_argument('--report',action='store_true')
    a=p.parse_args()
    if not 0<=a.duration_minutes<=1440 or a.interval_seconds<60:p.error('invalid duration or polling interval')
    if a.report:
        if not a.db.is_file():p.error('database not found')
        with closing(sqlite3.connect(a.db,timeout=10)) as db:out=report(db)
    else:out=run(a.db,a.duration_minutes,a.interval_seconds)
    print(json.dumps(out,indent=2,allow_nan=False))


if __name__=='__main__':main()
