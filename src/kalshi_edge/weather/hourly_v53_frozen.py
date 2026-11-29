"""V53: fixed late-fold V52 calibration on the existing read-only shadow journal."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3
from .hourly_v50_calibration import apply, stamp, IDENTITY

START=datetime(2026,11,29,9,tzinfo=timezone.utc)
ARCHIVE_END=datetime(2026,11,28,2,tzinfo=timezone.utc)
PARAMS={'short':dict(slope=1.,offset=-.25,floor=0.),'long':dict(slope=1.,offset=-.25,floor=.01)}


def compare(rows):
    buckets=defaultdict(lambda:defaultdict(list));seen=set()
    for r in rows:
        t,a,c=(stamp(r[k]) for k in ('target_utc','asof','captured_at'))
        lead=r['lead_minutes'];key=(r['city'],t,lead)
        if key in seen or not a<=c<t or lead not in (5,15,30,45,60):raise ValueError('INVALID_FROZEN_COHORT')
        seen.add(key)
        if r['result'] not in (None,'yes','no'):raise ValueError('INVALID_FROZEN_RESULT')
        p=apply(r['shadow_probability_yes'],IDENTITY)
        q=apply(p,PARAMS['short' if lead<=15 else 'long'])
        if a<ARCHIVE_END:continue
        period='prospective' if a>=START else 'pre_freeze'
        identity=(period,r['policy_sha256'],r['baseline_sha256'])
        buckets[identity][key[:2]].append((c,a,-lead,r['result'],p,q))
    out={'pre_freeze':[],'prospective':[]}
    for (period,ph,bh),events in sorted(buckets.items()):
        groups=[sorted(v,key=lambda x:x[:3]) for v in events.values()]
        report=dict(policy_sha256=ph,baseline_sha256=bh,city_hours=len(groups),pairs=sum(map(len,groups)),models={})
        for name,column in (('V30',4),('V53',5)):
            chosen=[next((x for x in seq if max(x[column],1-x[column])>=.9),None) for seq in groups]
            chosen=[x for x in chosen if x is not None]
            known=[x for x in chosen if x[3] is not None]
            correct=sum((x[column]>=.5)==(x[3]=='yes') for x in known)
            all_known=[x for seq in groups for x in seq if x[3] is not None]
            report['models'][name]=dict(qualified=len(chosen),verified=len(known),unresolved=len(chosen)-len(known),correct=correct,incorrect=len(known)-correct,
                accuracy=correct/len(known) if known and len(known)==len(chosen) else None,
                verified_only_accuracy=correct/len(known) if known else None,coverage=len(chosen)/len(groups),
                verified_pairs=len(all_known),brier=sum((x[column]-(x[3]=='yes'))**2 for x in all_known)/len(all_known) if all_known else None)
        out[period].append(report)
    return out


def audit(path):
    path=Path(path)
    out=dict(state='NO_SHADOW_JOURNAL',start=START.isoformat(),archive_end=ARCHIVE_END.isoformat(),parameters=PARAMS,invalid_snapshots=0,invalid_results=0,saved=0,pre_freeze=[],prospective=[],eligible_for_live_promotion=False,real_orders_enabled=False)
    if not path.is_file():return out
    from .hourly_v39_journal import TABLE, validate_snapshot
    from .hourly_market_results import verify_final_market
    from .hourly import listed_event_target
    rows=[]
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=3)) as conn:
        conn.execute('PRAGMA query_only=ON');conn.execute('BEGIN')
        tables={x[0] for x in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if TABLE not in tables:return out
        out['state']='RESEARCH_ONLY'
        for city,event,ticker,target,lead,raw,sha in conn.execute(f'SELECT * FROM {TABLE}'):
            out['saved']+=1
            try:
                r=validate_snapshot(raw,sha)
                if (city,event,ticker,target,lead)!=(r['city'],r['event_ticker'],r['ticker'],r['target_utc'],r['lead_minutes']) or listed_event_target(city,event)!=stamp(target):raise ValueError('FROZEN_IDENTITY_MISMATCH')
            except (ValueError,KeyError,TypeError,OverflowError,AttributeError):
                out['invalid_snapshots']+=1;continue
            result=None
            if 'weather_hourly_final_market_results' in tables:
                evidence=conn.execute('SELECT result,settled_at,received_at,market_raw,market_sha FROM weather_hourly_final_market_results WHERE city=? AND event_ticker=? AND market_ticker=?',(city,event,ticker)).fetchone()
                if evidence is not None:
                    try:result=verify_final_market(city,event,ticker,r['strike_f'],*evidence)
                    except (ValueError,KeyError,TypeError,OverflowError,AttributeError):out['invalid_results']+=1
            rows.append(dict(r,result=result))
    out.update(compare(rows));return out


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',type=Path,default=Path('data/weather/weatheredge.sqlite3'))
    a=p.parse_args();print(json.dumps(audit(a.db),indent=2,allow_nan=False))
