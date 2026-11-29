"""One-shot live input refresh and timestamp diagnostics; no orders or training."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import json
import math
import re
import sqlite3

CITIES = ('chicago', 'nyc', 'la-coastal', 'miami')


def index_status(path, city, asof):
    """Report stored evidence age, not upstream availability or trade readiness."""
    if asof.utcoffset() is None:
        raise ValueError('NAIVE_INDEX_CUTOFF')
    path = Path(path)
    if not path.is_file():
        return {'status': 'DATABASE_MISSING'}
    ms = int(asof.timestamp()*1000)
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=3)) as conn:
            conn.execute('PRAGMA query_only=ON')
            rows = conn.execute('''SELECT event_ms,received_at,temp_f,status,config_version,source_sha,payload
                FROM weather_hourly_index WHERE city=? AND event_ms<=?
                ORDER BY event_ms DESC LIMIT 500''', (city,ms))
            for event, receipt, temp, status, cfg, sha, payload in rows:
                try:
                    rt = datetime.fromisoformat(receipt.replace('Z','+00:00'))
                    raw = json.loads(payload)
                    if rt.utcoffset() is None or not isinstance(raw,dict):
                        continue
                    rt_ms = int(rt.timestamp()*1000)
                    basis = str(raw.get('receipt_basis','')).lower()
                    if ('backfill' in basis or 'synthetic' in basis or type(event) is not int
                            or not event<=rt_ms<=ms or type(temp) not in (int,float)
                            or not math.isfinite(temp) or not -130<temp<160
                            or abs(temp-round(temp,2))>1e-6 or status not in ('normal','degraded')
                            or not isinstance(cfg,str) or not cfg or not isinstance(sha,str)
                            or not re.fullmatch('[0-9a-f]{64}',sha) or raw.get('t')!=event
                            or raw.get('status')!=status or raw.get('config_version',cfg)!=cfg
                            or type(raw.get('contributors')) is not int or raw['contributors']<=0
                            or type(raw.get('v')) not in (int,float) or not math.isfinite(raw['v'])
                            or abs(raw['v']-temp)>1e-6):
                        continue
                except (ValueError,TypeError,AttributeError,OverflowError):
                    continue
                return dict(status='FRESH_CURRENT_INDEX' if ms-event<=600000 else 'STALE_CURRENT_INDEX',
                            event_utc=datetime.fromtimestamp(event/1000,tz=timezone.utc).isoformat(),
                            received_at=rt.astimezone(timezone.utc).isoformat(),
                            event_age_minutes=round((ms-event)/60000,3),
                            receipt_age_minutes=round((ms-rt_ms)/60000,3),
                            config_version=cfg)
    except (OSError,sqlite3.Error) as exc:
        return dict(status='INDEX_DATABASE_UNAVAILABLE',reason=str(exc)[:200])
    return {'status':'NO_RECEIVED_INDEX'}


async def refresh_index(path, *, collector=None, clock=None):
    """Use the existing official live collector once, then sample a new cutoff."""
    if collector is None:
        from .hourly import collect_hourly_once
        collector = collect_hourly_once
    clock = clock or (lambda: datetime.now(timezone.utc))
    path = Path(path)
    started = clock()
    before = {city:index_status(path,city,started) for city in CITIES}
    try:
        collection = await collector(path)
    except (OSError,sqlite3.Error,ValueError) as exc:
        collection = dict(state='UNAVAILABLE',reason=f'{type(exc).__name__}: {exc}'[:200])
    completed = clock()
    return dict(started_at=started.isoformat(),completed_at=completed.isoformat(),
                before=before,after={city:index_status(path,city,completed) for city in CITIES},
                collector=collection,real_orders_enabled=False)
