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
