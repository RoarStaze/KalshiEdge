from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v55_atmosphere import History, parse, fit_model, probability
T=datetime(2026,11,1,tzinfo=timezone.utc)
HEADER='station,valid,tmpf,dwpf,drct,sknt,mslp,skyc1,skyc2,skyc3,skyc4\n'

def csv_row(i,station,direction):
    t=T+timedelta(hours=i,minutes=-60)
    return f'{station},{t:%Y-%m-%d %H:%M},50,40,{direction},10,1010,BKN,M,M,M\n'

def row(i,lead=30):
    t=T+timedelta(hours=i); d=2 if i%2 else -2
    return dict(target_utc=t.isoformat(),asof=(t-timedelta(minutes=lead)).isoformat(),checked_at=(t+timedelta(minutes=10)).isoformat(),current=50.,mean=50.,sigma=1.,strike=50.,actual=50.+d,outcome=int(d>0))

P=dict(station_predictions_f={'KAAA1M':50.,'KBBB1M':50.})

def history(n=120):
    return History(parse(HEADER+''.join(csv_row(i,s,180 if i%2 else 0) for i in range(n) for s in ('AAA','BBB')),{'KAAA','KBBB'}))

def test_causal_weather_and_station_identity():
    raw=HEADER+csv_row(1,'AAA',180)+csv_row(1,'BBB',180)
    a=History(parse(raw,{'KAAA','KBBB'}));r=row(1)
    x=a.features('chicago',30,r,P)
    assert x is not None and x[2]<0 # northerly component for wind from south
    future='AAA,2026-11-01 00:29,50,40,0,10,1010,OVC,M,M,M\n'
    assert History(parse(raw+future,{'KAAA','KBBB'})).features('chicago',30,r,P)==x
    assert a.features('chicago',30,r,dict(station_predictions_f={'KAAA1M':50.,'KCCC1M':50.})) is None
    with pytest.raises(ValueError,match='IDENTITY'):parse(raw,{'KAAA'})

def test_fit_uses_earlier_labels_and_learns_new_signal():
    h=history();pool=[('chicago',30,row(i),P) for i in range(120)];cut=T+timedelta(hours=100)
    fit=fit_model(h,pool,cut)
    assert fit['unique_settlements']==100
    assert fit_model(h,[(*x[:2],dict(x[2],actual=99.),x[3]) if i>=100 else x for i,x in enumerate(pool)],cut)==fit
    for c,l,r,p in pool[100:]:
        q=probability(h,c,l,r,p,fit)
        assert (q>=.5)==bool(r['outcome'])
        assert q==probability(h,c,l,dict(r,actual=100.,outcome=0),p,fit)

def test_missing_and_conflicting_data():
    raw=HEADER+csv_row(1,'AAA',180)+csv_row(1,'AAA',0)+csv_row(1,'BBB',180)
    assert History(parse(raw,{'KAAA','KBBB'})).features('chicago',30,row(1),P) is None
    assert fit_model(history(),[('chicago',30,row(1),P)],T+timedelta(hours=3))['status']=='INSUFFICIENT_EVIDENCE'
