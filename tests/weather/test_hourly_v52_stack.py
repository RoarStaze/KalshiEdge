from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v52_stack import stack
T=datetime(2026,11,1,tzinfo=timezone.utc)

def row(i,p=.5,q=.99,y=1,lead=30):
    t=T+timedelta(hours=i)
    return dict(city='chicago',lead_minutes=lead,target_utc=t.isoformat(),asof=(t-timedelta(minutes=lead)).isoformat(),checked_at=(t+timedelta(minutes=10)).isoformat(),outcome=y,probabilities={'V30':p},raw_v43a=q)

def test_blend_and_calibration_frozen_before_test():
    val=[row(i,p=.5,q=.99 if i%2 else .01,y=i%2) for i in range(160)]
    final=[row(i,p=.5,q=.99 if i%2 else .01,y=i%2) for i in range(162,180)]
    cutoff=T+timedelta(hours=161)
    out,meta=stack(val,cutoff,final)
    assert meta['weight']>0 and meta['calibration_city_hours']>=48
    assert len(out)==len(final) and all((r['probabilities']['V52']>=.5)==bool(r['outcome']) for r in out)
    changed,other=stack(val,cutoff,[dict(r,outcome=1-r['outcome']) for r in final])
    assert other==meta and [r['probabilities'] for r in changed]==[r['probabilities'] for r in out]

def test_missing_candidates_and_sparse_evidence_preserve_baseline():
    cutoff=T+timedelta(hours=20)
    final=[row(21,p=.7,q=None)]
    out,meta=stack([row(i) for i in range(10)],cutoff,final)
    assert meta['weight']==0 and out[0]['probabilities']['V52']==.7

def test_duplicate_late_and_overlapping_rows_fail_closed():
    val=[row(i) for i in range(10)];cutoff=T+timedelta(hours=20)
    with pytest.raises(ValueError,match='DUPLICATE'):stack(val+[val[0]],cutoff,[])
    with pytest.raises(ValueError,match='LATE'):stack(val,T+timedelta(hours=5),[])
    with pytest.raises(ValueError,match='TEST'):stack(val,cutoff,[row(10)])
