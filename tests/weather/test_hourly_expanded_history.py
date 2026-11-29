from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather import hourly_expanded_history as h

T=datetime(2026,8,30,tzinfo=timezone.utc)

def ms(d): return int(d.timestamp()*1000)

def test_full_history_and_actual_coverage():
    rows=[dict(event_ms=ms(T+timedelta(minutes=i)),status=s) for i,s in [(0,'normal'),(1,'degraded'),(1439,'normal'),(1440,'normal'),(2880,'normal')]]
    result=h.coverage(rows,T,T+timedelta(days=2))
    assert result['observed_minutes']==4
    assert result['normal_minutes']==3
    assert result['expected_minutes']==2880
    assert result['observed_days']==2
    assert result['first_event_utc']==T.isoformat()
    assert result['last_event_utc']==(T+timedelta(days=1)).isoformat()


def test_membership_before_first_market_and_publication_gate():
    def cfg(version,e,p,stations):
        return dict(version=version,effective_at_ms=ms(T+timedelta(hours=e)),published_at_ms=ms(T+timedelta(hours=p)),stations=[dict(station_id=s) for s in stations])
    old=('KAAA1M','KBBB1M','KCCC1M');new=('KDDD1M','KEEE1M','KFFF1M')
    registry=h.Membership({'chicago':[cfg('a',0,1,old),cfg('b',10,9,new)]})
    assert registry.members('chicago','a',ms(T+timedelta(minutes=30)),ms(T+timedelta(hours=2))) is None
    assert registry.members('chicago','a',ms(T+timedelta(hours=2)),ms(T+timedelta(hours=3)))==old
    assert registry.members('chicago','a',ms(T+timedelta(hours=9)),ms(T+timedelta(hours=10))) is None
    assert registry.members('chicago','b',ms(T+timedelta(hours=8)),ms(T+timedelta(hours=10))) is None
    assert registry.members('chicago','b',ms(T+timedelta(hours=9)),ms(T+timedelta(hours=10)))==new
    assert registry.members('nyc','a',ms(T+timedelta(hours=2)),ms(T+timedelta(hours=3))) is None
    assert registry.station_ids==set(old+new)
