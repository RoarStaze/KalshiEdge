from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v51_risk_policy import evaluate_risk_policy

T=datetime(2026,11,1,tzinfo=timezone.utc)

def row(i,p,y=1,lead=30):
    t=T+timedelta(hours=i)
    return dict(city='chicago',lead_minutes=lead,target_utc=t.isoformat(),asof=(t-timedelta(minutes=lead)).isoformat(),checked_at=(t+timedelta(minutes=10)).isoformat(),outcome=y,probabilities={'V30':p})


def test_select_on_later_validation_and_freeze_before_test():
    val=[row(i,.85) for i in range(72)]+[row(i,.95 if i%2 else .85) for i in range(72,120)]
    cutoff=T+timedelta(hours=121)
    final=[row(i,.95 if i%2 else .85) for i in range(122,142)]
    result=evaluate_risk_policy(val,cutoff,final)
    assert result['calibration_city_hours']>=48
    assert result['selected']['model']!='V30'
    assert result['test']['V51']['correct']>result['test']['V30']['correct']
    assert result['test']['V51']['incorrect']==0
    changed=evaluate_risk_policy(val,cutoff,[dict(r,outcome=0) for r in final])
    assert changed['selected']==result['selected'] and changed['validation']==result['validation']
    assert changed['test']['V51']['decisions']==result['test']['V51']['decisions']


def test_sparse_validation_retains_incumbent_and_duplicate_rejected():
    val=[row(i,.95) for i in range(10)]
    cutoff=T+timedelta(hours=12)
    result=evaluate_risk_policy(val,cutoff,[row(13,.95),row(14,.89)])
    assert result['selected']=={'model':'V30','threshold':.9}
    assert result['test']['V30']==result['test']['V51']
    with pytest.raises(ValueError,match='DUPLICATE'):evaluate_risk_policy(val+[val[0]],cutoff,[])
    with pytest.raises(ValueError,match='LATE'):evaluate_risk_policy(val,T+timedelta(hours=5),[])


def test_selection_counts_one_earliest_per_city_hour():
    cutoff=T+timedelta(hours=12)
    final=[row(13,.95,0,60),row(13,.95,1,15),row(14,.95,1)]
    r=evaluate_risk_policy([],cutoff,final)
    assert r['test']['V51']['decisions']==2
    assert r['test']['V51']['correct']==1
    assert r['test']['V51']['incorrect']==1
