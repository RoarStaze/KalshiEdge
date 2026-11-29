from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v47_trajectory import Trajectory, evaluate_trajectory

T=datetime(2026,11,1,tzinfo=timezone.utc)

def row(hour,lead,current,*,delay=10,cfg='a'):
    t=T+timedelta(hours=hour); a=t-timedelta(minutes=lead); e=a-timedelta(minutes=delay)
    return dict(target_utc=t.isoformat(),asof=a.isoformat(),index_event_utc=e.isoformat(),checked_at=(t+timedelta(minutes=10)).isoformat(),source_config_version=cfg,current=current,mean=50.,sigma=.8,strike=50.,actual=52.,outcome=1)

def group(lead,rows,city='chicago'):
    return dict(meta=dict(city=city,lead_minutes=lead),pairs=[(r,{}) for r in rows])

def test_trajectory_excludes_future_receipts_and_wrong_configuration():
    r=row(10,15,50.5)
    past=[group(45,[row(10,45,49.)]),group(30,[row(10,30,49.75)])]
    slope=Trajectory(past).slope('chicago',r,60)
    assert slope==pytest.approx(3.)
    future=dict(row(10,5,10.),asof=(T+timedelta(hours=9,minutes=46)).isoformat(),index_event_utc=(T+timedelta(hours=9,minutes=26)).isoformat())
    other=group(60,[row(10,60,10.,cfg='b')])
    assert Trajectory(past+[group(5,[future]),other]).slope('chicago',r,60)==slope
    assert Trajectory(past).slope('nyc',r,60) is None

def test_identical_points_do_not_multiply_evidence():
    r=row(10,15,50.5); a=row(10,45,49.)
    b=dict(a,asof=(T+timedelta(hours=9,minutes=20)).isoformat())
    assert Trajectory([group(45,[a]),group(30,[b])]).slope('chicago',r,60) is None

def test_selection_retains_full_cohort_and_ignores_future_labels():
    groups=[group(l,[row(i,l,50.5-(l-15)*.05) for i in range(100)]) for l in (45,30,15)]
    def item(r):return dict(city='chicago',lead_minutes=15,target_utc=r['target_utc'],outcome=r['outcome'],probabilities={'V30':.5})
    rows=[r for r,p in groups[-1]['pairs']]
    val=[item(r) for r in rows[40:70]]; final=[item(r) for r in rows[71:]]
    tc=T+timedelta(hours=39);sc=T+timedelta(hours=70)
    out,meta=evaluate_trajectory(groups,[],tc,sc,val,final)
    assert len(out)==len(final) and meta['selected_groups']==1
    assert all(r['probabilities']['V47']>.5 for r in out)
    again,meta2=evaluate_trajectory(groups,[],tc,sc,val,[dict(r,outcome=0) for r in final])
    assert meta==meta2 and [r['probabilities'] for r in out]==[r['probabilities'] for r in again]
