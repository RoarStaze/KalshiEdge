from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v42_selective import evaluate, select_policy
T=datetime(2026,11,1,tzinfo=timezone.utc)
def row(i,p24,p30,y,lead=30):
    t=T+timedelta(hours=i)
    return dict(city='chicago',lead_minutes=lead,target_utc=t.isoformat(),asof=(t-timedelta(minutes=lead)).isoformat(),checked_at=(t+timedelta(minutes=10)).isoformat(),outcome=y,probabilities={'V24':p24,'V30':p30})

def test_consensus_recovers_correct_decisions_without_more_errors():
    val=[row(i,.96,.95,1) for i in range(30)]+[row(i,.97,.87,1) for i in range(30,40)]+[row(40,.2,.95,0)]
    cutoff=T+timedelta(hours=42)
    result=select_policy(val,cutoff)
    assert result['selected']=='CONSENSUS_EXPAND'
    assert result['validation']['CONSENSUS_EXPAND']['correct']==40
    final=[row(43,.97,.87,1),row(44,.2,.95,0)]
    out=evaluate(final,result['selected'],result['supported_groups'])
    assert out['correct']==1 and out['incorrect']==0 and out['available_city_hours']==2
    assert evaluate([dict(r,outcome=1-r['outcome']) for r in final],result['selected'],result['supported_groups'])['decisions']==out['decisions']

def test_fallback_and_validation_cutoff():
    val=[row(i,.95,.95,1) for i in range(30)]
    assert select_policy(val,T+timedelta(hours=31))['selected']=='V30_ONLY'
    with pytest.raises(ValueError,match='LATE_VALIDATION'):
        select_policy(val,T+timedelta(hours=29))
    assert evaluate([row(40,.2,.95,1,lead=15)],'CONSENSUS_CONFIRM',[['chicago',30]])['correct']==1

def test_first_eligible_per_city_hour_and_duplicate_rejected():
    rows=[row(40,.96,.95,1,lead=60),row(40,.02,.02,0,lead=15)]
    out=evaluate(rows,'V30_ONLY',[])
    assert out['decisions']==1 and out['correct']==1
    with pytest.raises(ValueError,match='DUPLICATE'):
        evaluate(rows+[rows[0]],'V30_ONLY',[])
