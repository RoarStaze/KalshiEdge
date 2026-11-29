from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v21_tendency import tendency, fit_tendency, tendency_forecast

T=datetime(2026,11,28,12,tzinfo=timezone.utc)
RUN=T-timedelta(hours=3)
IDS=('KAAA1M','KBBB1M','KCCC1M')
WEIGHTS=dict(zip(IDS,(.5,.3,.2)))

def archive(bias=0):
    return {s[:-2]: {T-timedelta(hours=1):{RUN:40+i+bias}, T:{RUN:42+2*i+bias}} for i,s in enumerate(IDS)}

def test_same_cycle_tendency_cancels_absolute_bias_and_interpolates():
    anchor=T-timedelta(minutes=30)
    assert tendency(archive(),WEIGHTS,RUN,T,anchor)==pytest.approx(1.35)
    assert tendency(archive(20),WEIGHTS,RUN,T,anchor)==pytest.approx(1.35)

def test_missing_exact_cycle_is_not_replaced_by_later_cycle():
    data=archive(); data['KAAA'][T-timedelta(hours=1)]={RUN+timedelta(hours=1):40}
    assert tendency(data,WEIGHTS,RUN,T,T-timedelta(minutes=30)) is None

def test_full_previous_hour_plus_partial_hour():
    data=archive()
    for i,s in enumerate(IDS): data[s[:-2]][T-timedelta(hours=2)]={RUN:38+i}
    assert tendency(data,WEIGHTS,RUN,T,T-timedelta(minutes=75))==pytest.approx(3.2)

def test_prediction_and_fit():
    r={'current':50.,'mean':49.,'sigma':1.,'p':.2,'strike':51.,'outcome':1}
    p={'v21_delta_f':2.}
    rows=[(r,p)]*48
    w=fit_tendency(rows)
    assert w>0
    q=tendency_forecast(r,p,w)
    assert q['p']>r['p']
    assert q['p']==tendency_forecast(dict(r,outcome=0,actual=-99),p,w)['p']
    assert tendency_forecast(r,{},w)==r
    assert fit_tendency(rows[:10])==0.
