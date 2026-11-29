"""Prospective shadow journal, separate from production weather forecasts."""
from contextlib import closing
from datetime import datetime, timezone, timedelta
from pathlib import Path
import hashlib
import json
import math
import re
import sqlite3

CITIES=('chicago','nyc','la-coastal','miami')
TABLE='weather_hourly_v30_shadow_snapshots'


def stamp(s):
    t=datetime.fromisoformat(s.replace('Z','+00:00')) if isinstance(s,str) else s
    if t.utcoffset() is None:raise ValueError('NAIVE_SHADOW_TIME')
    return t.astimezone(timezone.utc)


def digest(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def _validate(r):
    if (r['city'] not in CITIES or r['status']!='SHADOW_PROBABILITY'
            or r['live_ready'] is not False or r['real_orders_enabled'] is not False
            or r['lead_minutes'] not in (5,15,30,45,60)
            or r['policy_kind'] not in ('V14','V30_CHAIN','POOLED_RIDGE')
            or not re.fullmatch('[A-Z0-9][A-Z0-9.-]{5,160}',r['ticker'])
            or '-' not in r['ticker'] or not stamp(r['asof'])<stamp(r['target_utc'])):
        raise ValueError('INVALID_SHADOW_SNAPSHOT')
    for k in ('baseline_probability_yes','shadow_probability_yes','strike_f'):
        v=r[k]
        if type(v) not in (int,float) or not math.isfinite(v) or (k!='strike_f' and not 0<=v<=1):
            raise ValueError('INVALID_SHADOW_VALUE')


def validate_snapshot(raw,sha):
    if digest(raw)!=sha:raise ValueError('SHADOW_DIGEST_MISMATCH')
    r=json.loads(raw);_validate(r)
    if (r['event_ticker']!=r['ticker'].rsplit('-',1)[0]
            or not stamp(r['asof'])<=stamp(r['captured_at'])<stamp(r['target_utc'])
            or stamp(r['captured_at'])-stamp(r['asof'])>timedelta(seconds=60)
            or any(not re.fullmatch('[0-9a-f]{64}',r[k]) for k in ('policy_sha256','baseline_sha256'))):
        raise ValueError('INVALID_SHADOW_PROVENANCE')
    return r


def freeze(conn,row,captured,policy_sha,baseline_sha):
    _validate(row)
    if not stamp(row['asof'])<=captured<stamp(row['target_utc']) or captured-stamp(row['asof'])>timedelta(seconds=60):return 0
    r=dict(row,event_ticker=row['ticker'].rsplit('-',1)[0],captured_at=captured.isoformat(),policy_sha256=policy_sha,baseline_sha256=baseline_sha)
    raw=json.dumps(r,sort_keys=True,separators=(',',':'),allow_nan=False);sha=digest(raw)
    validate_snapshot(raw,sha)
    conn.execute(f'''CREATE TABLE IF NOT EXISTS {TABLE}(
        city TEXT NOT NULL,event_ticker TEXT NOT NULL,market_ticker TEXT NOT NULL,
        target_utc TEXT NOT NULL,lead_minutes INTEGER NOT NULL,
        forecast_json TEXT NOT NULL,forecast_sha TEXT NOT NULL,
        PRIMARY KEY(city,target_utc,lead_minutes))''')
    return conn.execute(f'INSERT OR IGNORE INTO {TABLE} VALUES(?,?,?,?,?,?,?)',
        (r['city'],r['event_ticker'],r['ticker'],r['target_utc'],r['lead_minutes'],raw,sha)).rowcount


def capture_shadow(path):
    from .hourly_v33_shadow_policy import load_policy
    from .hourly_v35_archive_baseline import load_pack
    from .hourly_v34_live_bridge import shadow_city
    path=Path(path);policy=path.parent/'v33-shadow-policy.json';baseline=path.parent/'v35-archive-baseline.json'
    if not policy.is_file() or not baseline.is_file():return dict(state='ARTIFACTS_MISSING',inserted=0,real_orders_enabled=False)
    ph=hashlib.sha256(policy.read_bytes()).hexdigest();bh=hashlib.sha256(baseline.read_bytes()).hexdigest()
    artifact=load_policy(policy);pack=load_pack(baseline,artifact)
    if ph!=hashlib.sha256(policy.read_bytes()).hexdigest() or bh!=hashlib.sha256(baseline.read_bytes()).hexdigest():raise ValueError('SHADOW_ARTIFACT_CHANGED')
    rows=[];asof=datetime.now(timezone.utc)
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=3)) as conn:
        conn.execute('PRAGMA query_only=ON');conn.execute('BEGIN')
        for city in CITIES:
            try:rows.append(shadow_city(conn,city,asof,artifact,pack=pack))
            except (ValueError,KeyError,TypeError,OverflowError,sqlite3.Error,AttributeError) as exc:rows.append(dict(city=city,status='UNAVAILABLE',reason=str(exc)[:180]))
    inserted=0
    with closing(sqlite3.connect(path,timeout=3)) as conn:
        for row in rows:
            if row['status']=='SHADOW_PROBABILITY':inserted+=freeze(conn,row,datetime.now(timezone.utc),ph,bh)
        conn.commit()
    return dict(state='COLLECTING',inserted=inserted,asof=asof.isoformat(),forecasts=rows,real_orders_enabled=False)


def score_rows(rows):
    out={}
    for group in ('advanced','baseline_only'):
        selected=[r for r in rows if (r['policy_kind']!='V14')==(group=='advanced')]
        n=len(selected)
        result=dict(pairs=n,unique_city_hours=len({(r['city'],r['target_utc']) for r in selected}))
        for name in ('baseline','shadow'):
            pairs=[(r[name+'_probability_yes'],r['result']=='yes') for r in selected]
            correct=sum((p>=.5)==y for p,y in pairs)
            result.update({name+'_correct':correct,name+'_accuracy':correct/n if n else None,
                           name+'_brier':sum((p-y)**2 for p,y in pairs)/n if n else None})
        out[group]=result
    return out


def audit(path):
    from .hourly_market_results import verify_final_market
    path=Path(path);out=dict(state='NO_SHADOW_JOURNAL',saved=0,verified=0,unresolved=0,invalid=0,real_orders_enabled=False)
    scored=[]
    if not path.is_file():return out
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=3)) as conn:
        conn.execute('PRAGMA query_only=ON')
        tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if TABLE not in tables:return out
        out['state']='COLLECTING'
        for city,event,ticker,target,lead,raw,sha in conn.execute(f'SELECT * FROM {TABLE}'):
            out['saved']+=1
            try:
                r=validate_snapshot(raw,sha)
                if (city,event,ticker,target,lead)!=(r['city'],r['event_ticker'],r['ticker'],r['target_utc'],r['lead_minutes']):raise ValueError('SHADOW_IDENTITY_MISMATCH')
                evidence=conn.execute('''SELECT result,settled_at,received_at,market_raw,market_sha
                    FROM weather_hourly_final_market_results WHERE city=? AND event_ticker=? AND market_ticker=?''',(city,event,ticker)).fetchone() if 'weather_hourly_final_market_results' in tables else None
                if evidence is None:
                    out['unresolved']+=1;continue
                y=verify_final_market(city,event,ticker,r['strike_f'],*evidence)
                if stamp(evidence[1])<stamp(target):raise ValueError('SHADOW_SETTLEMENT_BEFORE_TARGET')
                scored.append(dict(r,result=y));out['verified']+=1
            except (ValueError,KeyError,TypeError,OverflowError,AttributeError):out['invalid']+=1
    out.update(score_rows(scored));return out


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',type=Path,default=Path('data/weather/weatheredge.sqlite3'))
    a=p.parse_args();print(json.dumps(audit(a.db),indent=2,allow_nan=False))
