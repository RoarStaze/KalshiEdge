"""V35 offline V14 training pack. Archived receipts remain explicitly assumed."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import argparse
import hashlib
import json
import math

SCHEMA='V35_ARCHIVE_BASELINE_V1'


def stamp(value):
    t=datetime.fromisoformat(value.replace('Z','+00:00')) if isinstance(value,str) else value
    if t.utcoffset() is None:
        raise ValueError('NAIVE_ARCHIVE_TIME')
    return t.astimezone(timezone.utc)


def training_rows(rows, cutoff):
    eligible=sorted((r for r in rows if cutoff-timedelta(days=8)<=stamp(r['target_utc'])<cutoff
        and stamp(r['target_utc'])<=stamp(r['label_received_at'])<=cutoff
        and type(r.get('diurnal_delta_f')) in (int,float) and math.isfinite(r['diurnal_delta_f'])),key=lambda r:stamp(r['target_utc']))
    times=[stamp(r['target_utc']) for r in eligible]
    if len(times)!=len(set(times)):
        raise ValueError('DUPLICATE_ARCHIVE_TRAINING_TARGET')
    start=0; segments=[]
    for i in range(1,len(times)):
        if times[i]-times[i-1]!=timedelta(hours=1):
            segments.append(eligible[start:i]);start=i
    segments.append(eligible[start:])
    for segment in reversed(segments):
        if len(segment)>=72:
            return segment,'CONTIGUOUS_ARCHIVE'
    if len(eligible)>=72:
        return eligible,'GAPPED_ARCHIVE'
    return [],'INSUFFICIENT_ARCHIVE_HISTORY'


def resolve_policy(artifact,city,lead):
    return artifact['policies'].get(f'{city}:{lead}') or dict(kind='V14',selection_cutoff=artifact['selection_label_cutoff'])


def merge_diurnal(live,archive,asof):
    # Archive is only a prior-day analogue, never an anchor or current slope.
    ms=int(asof.timestamp()*1000);combined={r[0]:tuple(r) for r in live}
    for r in archive:
        event,receipt,_,_=r
        if ms-3*86400000<=event<=ms-12*3600000 and event<=receipt<=ms:
            combined.setdefault(event,tuple(r))
    return sorted(combined.values())


def read_city_points(city,metadata,index_cache,station_cache,end, *, start=None):
    from .hourly_historical_backtest import (_read_cached_window,_cached_window_path,
        parse_archive_calibration_timeline,decode_archive_page)
    from .hourly_physics import API
    source=next(g['source_index'] for g in metadata['baseline_source_groups']
                if g['city']==city and 'source_index' in g)
    url=f'{API}/live_data/weather/{city}/calibrations'
    manifest=next(s for s in metadata['sources'] if s['url']==url and s['params']=={})
    key=hashlib.sha256(json.dumps([url,{}],sort_keys=True).encode()).hexdigest()
    raw=(station_cache/(key+'.raw')).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=manifest['sha256']:
        raise ValueError('CALIBRATION_CACHE_DIGEST')
    timeline=parse_archive_calibration_timeline(json.loads(raw),city)
    floor=start if start is not None else end-timedelta(days=11);points={}
    for window in source['response_manifest']:
        lo,hi=stamp(window['window_start_utc']),stamp(window['window_end_utc'])
        if hi<=floor or lo>=end:continue
        a,b=int(lo.timestamp()*1000),int(hi.timestamp()*1000)-1
        path=_cached_window_path(index_cache,city,a,b)
        raw=_read_cached_window(path,city,a,b)
        if raw is None or hashlib.sha256(raw).hexdigest()!=window['source_response_sha256']:
            raise ValueError('INDEX_CACHE_MISSING_OR_DIGEST:'+path.name)
        for row in decode_archive_page(json.loads(raw),city,a,b,calibrations=timeline):
            event=row['event_ms']
            if event in points and points[event]!=row:raise ValueError('CONFLICTING_ARCHIVE_POINT')
            points[event]=row
    return sorted(points.values(),key=lambda r:r['event_ms'])


def build_pack(payload,index_cache,station_cache,end):
    from .hourly_historical_backtest import archive_index_cases,LEAD_MINUTES
    from .hourly_v14 import fit_v14
    from .hourly import CITIES
    entries=[];analogues=[];errors={}
    for city in CITIES:
        try:
            points=read_city_points(city,payload['metadata'],index_cache,station_cache,end)
            configs=sorted({r['config_version'] for r in points})
            floor=int((end-timedelta(days=3)).timestamp()*1000)
            for cfg in configs:
                analogues.append(dict(city=city,config=cfg,points=[(r['event_ms'],r['available_ms'],r['temp_f'],r['status']) for r in points if r['config_version']==cfg and r['event_ms']>=floor]))
            for lead in LEAD_MINUTES:
                cases=archive_index_cases(points,end,lead_minutes=lead)
                for cfg in configs:
                    rows,mode=training_rows([r for r in cases if r['source_config_version']==cfg],end)
                    if not rows:continue
                    try:
                        try:
                            params=fit_v14(rows)
                            use_diurnal=True
                        except ValueError as exc:
                            if str(exc)!='INSUFFICIENT_DIURNAL_DIVERSITY':raise
                            params=fit_v14(rows,use_diurnal=False)
                            use_diurnal=False
                        entries.append(dict(city=city,config=cfg,lead=lead,mode=mode,
                            use_diurnal=use_diurnal,train_hours=len(rows),last_target=rows[-1]['target_utc'],parameters=params))
                    except (ValueError,KeyError,TypeError,OverflowError,ZeroDivisionError) as exc:
                        errors[f'{city}:{lead}:{cfg}']=str(exc)[:160]
        except (OSError,ValueError,KeyError,TypeError,StopIteration,OverflowError) as exc:
            errors[city]=f'{type(exc).__name__}: {exc}'[:200]
    return dict(schema=SCHEMA,cutoff=end.isoformat(),entries=entries,analogues=analogues,source_errors=errors,original_receipts_verified=False,live_ready=False,real_orders_enabled=False)


def pack_identity(artifact):
    return dict(schema=SCHEMA,source_sha256=artifact['source_sha256'])


def load_pack(path,artifact):
    from .hourly_v23_fast import read_pairs
    pack=read_pairs(Path(path),pack_identity(artifact))
    if pack.get('schema')!=SCHEMA or pack.get('live_ready') is not False or pack.get('real_orders_enabled') is not False:
        raise ValueError('INVALID_ARCHIVE_BASELINE_PACK')
    return pack


def baseline_entry(pack,city,cfg,lead,asof):
    if pack is None:return None,[]
    cutoff=stamp(pack['cutoff'])
    if not cutoff<=asof<=cutoff+timedelta(days=8):return None,[]
    entry=next((r for r in pack['entries'] if (r['city'],r['config'],r['lead'])==(city,cfg,lead)),None)
    points=next((r['points'] for r in pack['analogues'] if (r['city'],r['config'])==(city,cfg)),[])
    return entry,points


def main():
    from .hourly_v23_fast import canonical,read_pairs,write_pairs
    from .hourly_v33_shadow_policy import load_policy
    from .hourly import CITIES
    from .hourly_historical_backtest import LEAD_MINUTES
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--days',type=int,default=90)
    p.add_argument('--end-utc',required=True)
    p.add_argument('--cache-dir',type=Path,default=Path('data/weather/v19_archive_cache'))
    p.add_argument('--index-cache-dir',type=Path,default=Path('data/weather/historical_archive_cache_v14'))
    p.add_argument('--policy',type=Path,default=Path('data/weather/v33-shadow-policy.json'))
    p.add_argument('--output',type=Path,default=Path('data/weather/v35-archive-baseline.json'))
    a=p.parse_args();end=stamp(a.end_utc)
    if not 1<=a.days<=90 or end>datetime.now(timezone.utc):p.error('invalid historical range')
    artifact=load_policy(a.policy)
    identity=dict(start=(end-timedelta(days=a.days)).isoformat(),end=end.isoformat(),cities=list(CITIES),leads=list(LEAD_MINUTES),feature_version='V23_ASOS_LAMP_V1')
    path=a.cache_dir/'fast_pairs_v23'/(hashlib.sha256(canonical(identity).encode()).hexdigest()+'.json')
    payload=read_pairs(path,identity)
    if hashlib.sha256(path.read_bytes()).hexdigest()!=artifact['source_sha256']:raise ValueError('POLICY_SOURCE_CACHE_MISMATCH')
    pack=build_pack(payload,a.index_cache_dir,a.cache_dir/'station',end)
    if not pack['entries']:
        print(json.dumps(dict(status='NO_BASELINE_MODELS',source_errors=pack['source_errors']),indent=2));return 2
    write_pairs(a.output,pack_identity(artifact),pack)
    loaded=load_pack(a.output,artifact)
    print(json.dumps(dict(status='ARCHIVE_BASELINES_EXPORTED',models=len(loaded['entries']),groups=[{k:r[k] for k in ('city','config','lead','mode','use_diurnal','train_hours','last_target')} for r in loaded['entries']],source_errors=loaded['source_errors'],output=str(a.output)),indent=2))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
