from datetime import datetime,timedelta,timezone
import pytest
from kalshi_edge.weather.hourly_v45_pooled_temporal import PooledHistory, evaluate_pooled
T=datetime(2026,11,1,tzinfo=timezone.utc)

def row(i,lead=30,actual=52.,delay=10,cfg='a'):
    t=T+timedelta(hours=i)
    return dict(target_utc=t.isoformat(),asof=(t-timedelta(minutes=lead)).isoformat(),checked_at=(t+timedelta(minutes=delay)).isoformat(),source_config_version=cfg,current=50.,mean=50.,sigma=1.,strike=50.,actual=actual,outcome=int(actual>=50))

def group(lead,rows,city='chicago'):
    return dict(meta=dict(city=city,lead_minutes=lead),pairs=[(r,{}) for r in rows])

def test_pools_horizons_but_counts_each_hour_once():
    a=group(15,[row(i,15) for i in range(4,10)])
    b=group(45,[row(i,45) for i in range(4,10)])
    target=row(10)
    one=PooledHistory([a]).bias('chicago',30,target,2)
    assert one>0
    assert PooledHistory([a,b]).bias('chicago',30,target,2)==pytest.approx(one)
    assert PooledHistory([group(l,[row(9,l)]) for l in (5,15,45,60)]).bias('chicago',30,target,2) is None

def test_no_future_labels_other_city_or_configuration():
    target=row(10)
    a=group(15,[row(i,15) for i in range(4,10)])
    b=group(45,[row(i,45,actual=10.,delay=600) for i in range(4,10)])
    c=group(60,[row(i,60,actual=10.,cfg='b') for i in range(4,10)])
    d=group(30,[row(i,30,actual=10.) for i in range(4,10)],'nyc')
    e=group(5,[row(i,5,actual=10.) for i in range(10,16)])
    assert PooledHistory([a,b,c,d,e]).bias('chicago',30,target,6)==PooledHistory([a]).bias('chicago',30,target,6)

def test_validation_only_selection_and_full_cohort():
    rows=[row(i) for i in range(70)]
    groups=[group(30,rows),group(15,[row(i,15) for i in range(70)])]
    def item(r):return dict(city='chicago',lead_minutes=30,target_utc=r['target_utc'],outcome=r['outcome'],probabilities={'V30':.5})
    v=[item(r) for r in rows[12:45]];f=[item(r) for r in rows[46:]]
    cutoff=T+timedelta(hours=45,minutes=30)
    out,meta=evaluate_pooled(groups,cutoff,v,f)
    assert len(out)==len(f) and meta['selected_groups']==1
    assert all(r['probabilities']['V45']>.5 and r['probabilities']['V30']==.5 for r in out)
    assert all(r['probabilities']['V45']==.5 for r in evaluate_pooled(groups,cutoff,[],f)[0])
    changed=[*rows[:-1],dict(rows[-1],actual=10.,outcome=0)]
    again,meta2=evaluate_pooled([group(30,changed),groups[1]],cutoff,v,[*f[:-1],dict(f[-1],outcome=0)])
    assert meta==meta2 and [r['probabilities'] for r in out]==[r['probabilities'] for r in again]
