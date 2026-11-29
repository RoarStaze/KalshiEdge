import pytest
from kalshi_edge.weather.hourly_v32_decision import decision_audit


def row(hour,lead,p,y=1):
    from datetime import datetime,timedelta,timezone
    t=datetime(2026,11,1,hour,tzinfo=timezone.utc)
    return dict(city='chicago',lead_minutes=lead,target_utc=t.isoformat(),asof=(t-timedelta(minutes=lead)).isoformat(),outcome=y,probabilities={v:p for v in ('V14','V24','V30')})


def test_first_qualification_not_best_later():
    rows=[row(12,15,.99,1),row(12,60,.91,0),row(13,60,.8,1),row(13,30,.93,1),row(14,30,.6,1)]
    a=decision_audit(rows)['models']['V30']['0.90']
    assert a['decisions']==2 and a['correct']==1
    assert a['coverage']==pytest.approx(2/3)
    assert a['by_lead']=={'30':1,'60':1}
    assert a['mean_confidence']==pytest.approx(.92)
    assert decision_audit(rows)==decision_audit(list(reversed(rows)))


def test_no_qualification_and_wrong_time():
    r=row(12,30,.5)
    a=decision_audit([r])['models']['V30']['0.90']
    assert a['decisions']==0 and a['accuracy'] is None
    with pytest.raises(ValueError,match='CHRONOLOGY'):
        decision_audit([dict(r,asof=r['target_utc'])])
    with pytest.raises(ValueError,match='DUPLICATE'):
        decision_audit([r,r])


def test_ties_are_deterministic_and_labels_do_not_select():
    a=row(12,60,.92,0);b=row(12,30,.99,1);b['asof']=a['asof']
    x=decision_audit([b,a])['models']['V30']['0.90']
    assert x['correct']==0 and x['by_lead']=={'60':1}
    a['outcome']=1
    z=decision_audit([b,a])['models']['V30']['0.90']
    assert z['correct']==1 and z['by_lead']==x['by_lead']
