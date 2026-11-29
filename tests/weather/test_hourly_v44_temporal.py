from datetime import datetime,timedelta,timezone
import pytest
from kalshi_edge.weather.hourly_v44_temporal import History, corrected, evaluate_temporal
T=datetime(2026,11,1,tzinfo=timezone.utc)

def row(i,lead=30,actual=52.,delay=10,cfg='a'):
    t=T+timedelta(hours=i)
    return dict(target_utc=t.isoformat(),asof=(t-timedelta(minutes=lead)).isoformat(),checked_at=(t+timedelta(minutes=delay)).isoformat(),source_config_version=cfg,current=50.,mean=50.,sigma=1.,strike=50.,actual=actual,outcome=int(actual>=50))

def groups(rows):
    return [dict(meta=dict(city='chicago',lead_minutes=30),pairs=[(r,{}) for r in rows])]

def item(r):
    return dict(city='chicago',lead_minutes=30,target_utc=r['target_utc'],outcome=r['outcome'],probabilities={'V30':.5})

def test_bias_uses_only_received_prior_same_config_errors():
    target=row(10)
    history=[row(i) for i in range(4,10)]
    base=History(groups(history))
    q=corrected(base,'chicago',30,target,.5,2)
    assert q>.5
    changed=history+[row(10,actual=10),row(11,actual=10),row(3,cfg='b',actual=10)]
    assert corrected(History(groups(changed)),'chicago',30,target,.5,2)==q
    delayed=[dict(r,checked_at=(T+timedelta(hours=11)).isoformat()) for r in history]
    assert corrected(History(groups(delayed)),'chicago',30,target,.5,2) is None
    assert corrected(base,'chicago',30,dict(target,source_config_version='b'),.5,2) is None

def test_duplicates_and_invalid_chronology_are_rejected():
    with pytest.raises(ValueError,match='DUPLICATE'):History(groups([row(1),row(1)]))
    with pytest.raises(ValueError,match='CHRONOLOGY'):History(groups([row(1,delay=-1)]))

def test_selection_does_not_read_current_or_future_test_labels():
    rows=[row(i) for i in range(70)]; g=groups(rows)
    validation=[item(r) for r in rows[12:45]];final=[item(r) for r in rows[46:]]
    cutoff=T+timedelta(hours=45,minutes=30)
    out,meta=evaluate_temporal(g,cutoff,validation,final)
    assert len(out)==len(final) and meta['selected_groups']==1
    assert all(r['probabilities']['V44']>.5 for r in out)
    changed=rows[:-1]+[dict(rows[-1],actual=10.,outcome=0)]
    out2,meta2=evaluate_temporal(groups(changed),cutoff,validation,[*final[:-1],dict(final[-1],outcome=0)])
    assert meta==meta2 and [r['probabilities'] for r in out]==[r['probabilities'] for r in out2]
    assert all(r['probabilities']['V44']==.5 for r in evaluate_temporal(g,cutoff,[],final)[0])
