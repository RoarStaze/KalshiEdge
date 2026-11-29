from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v54_state import History, probability

T=datetime(2026,11,1,12,tzinfo=timezone.utc)
def point(i,v,cfg='a',delay=10,status='normal'):
    t=int((T+timedelta(minutes=i)).timestamp()*1000)
    return dict(event_ms=t,available_ms=t+delay*60000,temp_f=v,status=status,config_version=cfg)

def row():
    return dict(asof=(T+timedelta(minutes=10)).isoformat(),target_utc=(T+timedelta(minutes=40)).isoformat(),index_event_utc=T.isoformat(),current=50.,sigma=.8,strike=50.3,source_config_version='a')

def test_full_trajectory_detects_warming_and_cooling():
    up=History({'chicago':[point(i,50+i*.06) for i in range(-60,1)]})
    down=History({'chicago':[point(i,50-i*.06) for i in range(-60,1)]})
    for name in ('V54A','V54B'):
        assert probability(up,'chicago',row(),name)>.5
        assert probability(down,'chicago',row(),name)<.5

def test_no_future_or_late_observations_or_other_configuration():
    points=[point(i,50+i*.06) for i in range(-60,1)]
    base=probability(History({'chicago':points}),'chicago',row(),'V54A')
    # Different timestamps avoid introducing conflicting source data.
    extra=[point(1,10.),point(-61,10.,delay=200),point(-70,10.,cfg='b')]
    assert probability(History({'chicago':points+extra}),'chicago',row(),'V54A')==base
    assert probability(History({'chicago':points}),'chicago',dict(row(),current=49.),'V54A') is None

def test_sparse_conflicting_or_stale_inputs():
    assert probability(History({'chicago':[point(0,50.)]}),'chicago',row(),'V54B') is None
    with pytest.raises(ValueError,match='CONFLICT'):History({'chicago':[point(0,50.),point(0,49.)]})
    points=[point(i,50.) for i in range(-60,-20)]+[point(0,50.)]
    assert probability(History({'chicago':points}),'chicago',row(),'V54B') is None
