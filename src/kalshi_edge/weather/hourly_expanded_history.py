"""Research-only coverage and publication-gated historical station membership."""
from bisect import bisect_right
from datetime import datetime, timezone
import hashlib
import json


def _ms(t):
    if t.utcoffset() is None:
        raise ValueError('NAIVE_HISTORY_TIME')
    return int(t.timestamp()*1000)


def coverage(rows, start, end):
    lo,hi=_ms(start),_ms(end)
    if lo>=hi: raise ValueError('INVALID_HISTORY_RANGE')
    points={r['event_ms']:r['status'] for r in rows if lo<=r['event_ms']<hi}
    times=sorted(points)
    def iso(t): return datetime.fromtimestamp(t/1000,timezone.utc).isoformat()
    return dict(expected_minutes=(hi-lo)//60000,observed_minutes=len(times),
                normal_minutes=sum(s=='normal' for s in points.values()),
                observed_days=len({t//86400000 for t in times}),
                first_event_utc=iso(times[0]) if times else None,
                last_event_utc=iso(times[-1]) if times else None)


def read_verified_calibrations(city, metadata, station_cache):
    from .hourly_physics import API, parse_calibrations
    url=f'{API}/live_data/weather/{city}/calibrations'
    manifest=next(s for s in metadata['sources'] if s['url']==url and s['params']=={})
    key=hashlib.sha256(json.dumps([url,{}],sort_keys=True).encode()).hexdigest()
    raw=(station_cache/(key+'.raw')).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=manifest['sha256']:
        raise ValueError('CALIBRATION_CACHE_DIGEST')
    return parse_calibrations(json.loads(raw),city)


class Membership:
    """Consumes strictly parsed official calibration timelines, not market rows."""
    def __init__(self,timelines):
        self.timelines={}
        self.station_ids=set()
        for city,seq in timelines.items():
            times=[c['effective_at_ms'] for c in seq]
            if times!=sorted(set(times)): raise ValueError('INVALID_MEMBERSHIP_TIMELINE')
            self.timelines[city]=(times,tuple(seq))
            self.station_ids.update(m['station_id'] for c in seq for m in c['stations'])

    def members(self,city,cfg,asof,target):
        if asof>=target: return None
        times,seq=self.timelines.get(city,([],()))
        i=bisect_right(times,target)-1
        if i<0: return None
        c=seq[i]
        if c['version']!=cfg or c['published_at_ms']>asof: return None
        return tuple(sorted(m['station_id'] for m in c['stations']))
