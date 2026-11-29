from datetime import datetime, timedelta, timezone
import math
import pytest
from kalshi_edge.weather.hourly_v54_state import History as IndexHistory
from kalshi_edge.weather.hourly_v55_atmosphere import History as Atmosphere
from kalshi_edge.weather.hourly_v57_nonlinear import Combined, fit_combined, probability, interaction_features

T=datetime(2026,11,1,tzinfo=timezone.utc)
P={'station_predictions_f':{'KAAA1M':50.,'KBBB1M':50.}}

def row(i,lead=30):
    t=T+timedelta(minutes=i);a=t-timedelta(minutes=lead);e=a-timedelta(minutes=10)
    return dict(target_utc=t.isoformat(),asof=a.isoformat(),index_event_utc=e.isoformat(),source_config_version='a',current=50+8*math.sin((i-lead-10)*math.tau/1440),strike=50.)

def points():
    return [dict(event_ms=int((T+timedelta(minutes=i)).timestamp()*1000),available_ms=int((T+timedelta(minutes=i+10)).timestamp()*1000),temp_f=50+8*math.sin(i*math.tau/1440),config_version='a',status='normal') for i in range(5760)]

def atmosphere():
    seq=[(T+timedelta(minutes=i),(4.,1.,-1.,2.,1010.,.75,.0)[:6]) for i in range(0,5760,30)]
    return Atmosphere({'KAAA':seq,'KBBB':seq})

def groups():
    return [dict(meta=dict(city='chicago',lead_minutes=30),pairs=[(row(120),P)])]

def test_nonlinear_cross_terms_and_membership_cutoff():
    x=[0.]*25;y=[0.]*10;x[2]=2.;y[1]=3.
    f=interaction_features(x,y)
    assert 6. in f
    h=Combined(IndexHistory({'chicago':points()}),atmosphere(),groups())
    assert h.features(h.index,'chicago',30,'a',int((T+timedelta(minutes=60)).timestamp()*1000),int((T+timedelta(minutes=90)).timestamp()*1000),int((T+timedelta(minutes=50)).timestamp()*1000),row(90)['current']) is None
    assert h.members('chicago','a',int((T+timedelta(minutes=120)).timestamp()*1000))==('KAAA1M','KBBB1M')

def test_dense_fit_frozen_and_atmospheric_fallback():
    p=points();cut=T+timedelta(days=3)
    h=Combined(IndexHistory({'chicago':p}),atmosphere(),groups())
    f=fit_combined(h,cut)
    assert f['status']=='FITTED' and f['train_rows']>500
    changed=[dict(r,temp_f=90.) if r['available_ms']>cut.timestamp()*1000 else r for r in p]
    assert fit_combined(Combined(IndexHistory({'chicago':changed}),atmosphere(),groups()),cut)==f
    r=row(4560)
    q=probability(h,'chicago',30,r,P,f)
    assert q is not None and 0<=q<=1
    assert probability(h,'chicago',30,dict(r,actual=-50,outcome=0),P,f)==q
    assert probability(h,'chicago',30,r,{'station_predictions_f':{'KAAA1M':50.,'KCCC1M':50.}},f) is None
    assert fit_combined(Combined(h.index,Atmosphere({}),groups()),cut)['status']=='INSUFFICIENT_EVIDENCE'

def test_future_membership_change_does_not_rewrite_past():
    g=groups();g[0]['pairs'].append((row(4500),{'station_predictions_f':{'KAAA1M':50.,'KCCC1M':50.}}))
    h=Combined(IndexHistory({'chicago':points()}),atmosphere(),g)
    assert h.members('chicago','a',int((T+timedelta(minutes=200)).timestamp()*1000))==('KAAA1M','KBBB1M')
    assert h.members('chicago','a',int((T+timedelta(minutes=4500)).timestamp()*1000)) is None

def test_official_membership_enables_earlier_dense_training():
    from kalshi_edge.weather.hourly_expanded_history import Membership
    from kalshi_edge.weather.hourly_v54_state import ms
    start=ms(T.isoformat())
    registry=Membership({'chicago':[dict(version='a',effective_at_ms=start,
        published_at_ms=start,stations=[dict(station_id=s) for s in ('KAAA1M','KBBB1M','KCCC1M')])]})
    p={'station_predictions_f':dict.fromkeys(('KAAA1M','KBBB1M','KCCC1M'),50.)}
    late_groups=[dict(meta=dict(city='chicago',lead_minutes=30),pairs=[(row(1200),p)])]
    index=IndexHistory({'chicago':points()})
    original=Combined(index,atmosphere(),late_groups)
    expanded=Combined(index,atmosphere(),late_groups,official_membership=registry)
    r=row(600)
    a,t,e=(ms(r[k]) for k in ('asof','target_utc','index_event_utc'))
    args=(index,'chicago',30,'a',a,t,e,r['current'])
    assert original.features(*args) is None
    assert expanded.features(*args) is not None
    cut=T+timedelta(days=3)
    assert fit_combined(expanded,cut)['train_rows']>fit_combined(original,cut)['train_rows']
