from datetime import datetime, timedelta, timezone
import math
import pytest
from kalshi_edge.weather.hourly_v54_state import History
from kalshi_edge.weather.hourly_v56_dense import fit_dense, probability, features

T=datetime(2026,11,1,tzinfo=timezone.utc)
def points(days=4):
    return [dict(event_ms=int((T+timedelta(minutes=i)).timestamp()*1000),available_ms=int((T+timedelta(minutes=i+10)).timestamp()*1000),temp_f=50+8*math.sin(i*math.tau/1440),config_version='a',status='normal') for i in range(days*1440)]

def row(i,lead=30):
    t=T+timedelta(minutes=i); a=t-timedelta(minutes=lead); e=a-timedelta(minutes=10)
    return dict(target_utc=t.isoformat(),asof=a.isoformat(),index_event_utc=e.isoformat(),source_config_version='a',current=50+8*math.sin((i-lead-10)*math.tau/1440),strike=50.,sigma=1.)

def test_dense_fit_without_market_labels_and_future_invariance():
    p=points();cut=T+timedelta(days=3)
    f=fit_dense(History({'chicago':p}),cut)
    assert f['status']=='FITTED' and f['unique_settlements']>=48 and f['train_rows']>500
    changed=[dict(r,temp_f=90.) if r['available_ms']>cut.timestamp()*1000 else r for r in p]
    assert fit_dense(History({'chicago':changed}),cut)==f
    h=History({'chicago':p});r=row(3*1440+240)
    q=probability(h,'chicago',30,r,f)
    assert q is not None and .5<q<=1
    assert q==probability(h,'chicago',30,dict(r,actual=-50,outcome=0),f)

def test_anchor_and_late_observations():
    p=points();r=row(360)
    h=History({'chicago':p});x=features(h,'chicago',30,r)
    assert x is not None
    assert features(h,'chicago',30,dict(r,current=0.)) is None
    assert features(h,'nyc',30,r) is None
    assert features(h,'chicago',30,dict(r,source_config_version='b')) is None
    a=int(datetime.fromisoformat(r['asof']).timestamp()*1000)
    changed=[dict(v,temp_f=99.) if v['available_ms']>a else v for v in p]
    assert features(History({'chicago':changed}),'chicago',30,r)==x

def test_sparse_fit_retains_incumbent():
    h=History({'chicago':points(1)})
    f=fit_dense(h,T+timedelta(days=1))
    assert f['status']=='INSUFFICIENT_EVIDENCE'
    assert probability(h,'chicago',30,row(360),f) is None
