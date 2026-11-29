from datetime import datetime,timedelta,timezone
import pytest
from kalshi_edge.weather.hourly_v49_errors import audit
T=datetime(2026,11,1,tzinfo=timezone.utc)


def make(i,lead,y,p,q):
    t=T+timedelta(hours=i);a=t-timedelta(minutes=lead)
    r=dict(city='chicago',lead_minutes=lead,target_utc=t.isoformat(),asof=a.isoformat(),outcome=y,strike=50.,actual=51. if y else 49.,current=50.,probabilities={'V30':p,'V44':q})
    return r


def test_earliest_qualification_and_paired_flips():
    rows=[make(1,60,0,.95,.80),make(1,15,1,.95,.95),make(25,30,1,.20,.95)]
    # Different strikes can produce different outcomes within a city-hour.
    rows[1]['actual']=49.;rows[1]['strike']=48.
    out=audit(rows,models=('V30','V44'))
    assert out['pairs']==3 and out['city_hours']==2
    assert out['models']['V30']['qualified']['incorrect']==1
    assert out['models']['V44']['qualified']['correct']==2
    assert out['models']['V44']['paired']['rescued']==1
    assert out['models']['V30']['mistakes'][0]['lead_minutes']==60
    assert out['models']['V44']['qualified']['incorrect']==0


def test_blocks_preserve_repeated_horizons_and_equal_model_zero_delta():
    rows=[make(i*24+1,l,i%2,.95,.95) for i in range(10) for l in (15,30,60)]
    out=audit(rows,models=('V30','V44'))
    interval=out['models']['V44']['paired']['day_block_brier_delta']
    assert interval['blocks']==10 and interval['interval']==[0.,0.]
    assert out['models']['V44']['paired']['rescued']==0
    assert out['models']['V44']['paired']['harmed']==0
    assert out==audit(rows,models=('V30','V44'))


def test_reject_duplicate_and_label_mismatch():
    r=make(1,30,1,.9,.9)
    with pytest.raises(ValueError,match='DUPLICATE'):audit([r,r],models=('V30','V44'))
    with pytest.raises(ValueError,match='LABEL'):audit([dict(r,actual=49.)],models=('V30','V44'))
