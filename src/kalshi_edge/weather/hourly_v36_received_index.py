"""Current-only index features from genuinely received recent observations."""
from datetime import datetime, timezone
import json
import math
import re


def received_features(conn,city,cfg,asof):
    if asof.utcoffset() is None:
        raise ValueError('NAIVE_INDEX_CUTOFF')
    ms=int(asof.timestamp()*1000)
    points=[]
    for event,received,temp,status,sha,payload in conn.execute('''SELECT event_ms,received_at,temp_f,status,source_sha,payload
        FROM weather_hourly_index WHERE city=? AND config_version=? AND event_ms BETWEEN ? AND ?
        ORDER BY event_ms DESC''',(city,cfg,ms-7200000,ms)):
        receipt=datetime.fromisoformat(received.replace('Z','+00:00'))
        if receipt.utcoffset() is None:
            raise ValueError('INVALID_RECEIVED_INDEX')
        rt=int(receipt.timestamp()*1000)
        if rt>ms:continue
        raw=json.loads(payload)
        if not isinstance(raw,dict):raise ValueError('INVALID_RECEIVED_INDEX')
        basis=str(raw.get('receipt_basis','')).lower()
        if 'backfill' in basis or 'synthetic' in basis:continue
        if (type(event) is not int or rt<event or type(temp) not in (int,float)
                or not math.isfinite(temp) or not -130<temp<160 or abs(temp-round(temp,2))>1e-6
                or status not in ('normal','degraded') or not isinstance(sha,str)
                or not re.fullmatch('[0-9a-f]{64}',sha) or raw.get('t')!=event
                or raw.get('status')!=status or raw.get('config_version',cfg)!=cfg
                or type(raw.get('contributors')) is not int or raw['contributors']<=0
                or type(raw.get('v')) not in (int,float) or not math.isfinite(raw['v'])
                or abs(raw['v']-temp)>1e-6):
            raise ValueError('INVALID_RECEIVED_INDEX')
        points.append((event,rt,temp,status))
    if not points:raise ValueError('NO_RECEIVED_RECENT_INDEX')
    event,receipt,current,status=points[0]
    if ms-event>600000:raise ValueError('STALE_CURRENT_INDEX')
    def pick(preferred,low,high,name):
        rows=[p for p in points[1:] if low<=(event-p[0])/60000<=high]
        if not rows:raise ValueError('MISSING_'+name+'_INDEX_SLOPE')
        return min(rows,key=lambda p:abs((event-p[0])/60000-preferred))
    fast=pick(10,8,18,'FAST');slow=pick(30,24,42,'SLOW');base=pick(10,10,50,'BASELINE')
    def slope(p):return max(-5.,min(5.,(current-p[2])/((event-p[0])/3600000)))
    return dict(event_ms=event,current=current,status=status,fast_slope=slope(fast),slow_slope=slope(slow),
                max_receipt_delay_minutes=max((p[1]-p[0])/60000 for p in (points[0],fast,slow,base)))
