from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v50_calibration import evaluate_calibration, apply, fit

T=datetime(2026,11,1,tzinfo=timezone.utc)

def row(i,p,y,lead=30):
    t=T+timedelta(hours=i)
    return dict(city='miami',lead_minutes=lead,target_utc=t.isoformat(),asof=(t-timedelta(minutes=lead)).isoformat(),checked_at=(t+timedelta(minutes=10)).isoformat(),outcome=y,probabilities={'V30':p})


def test_calibration_reduces_overconfidence_and_preserves_identity():
    rows=[row(i,.99,int(i%4!=0)) for i in range(100)]
    f=fit(rows,T+timedelta(hours=101))
    assert f['global']['slope']<1 or f['global']['floor']>0
    assert .5<apply(.99,f['global'])<.99
    assert apply(1.,dict(slope=1.,offset=0.,floor=0.))==1.
    assert apply(0.,dict(slope=1.,offset=0.,floor=0.))==0.


def test_cutoffs_duplicates_and_sparse_fallback():
    rows=[row(i,.99,int(i%4!=0)) for i in range(100)]
    with pytest.raises(ValueError,match='LATE'):fit(rows,T+timedelta(hours=99))
    with pytest.raises(ValueError,match='DUPLICATE'):fit(rows+[rows[0]],T+timedelta(hours=101))
    out,meta=evaluate_calibration(rows[:10],T+timedelta(hours=101),[row(102,.99,1)])
    assert out[0]['probabilities']['V50']==.99 and meta['applied_pairs']==0


def test_frozen_selection_and_full_cohort():
    val=[row(i,.99,int(i%4!=0)) for i in range(100)]
    final=[row(i,.99,int(i%4!=0)) for i in range(102,120)]
    cutoff=T+timedelta(hours=101)
    out,meta=evaluate_calibration(val,cutoff,final)
    assert len(out)==len(final) and meta['applied_pairs']==len(final)
    again,meta2=evaluate_calibration(val,cutoff,[dict(r,outcome=1-r['outcome']) for r in final])
    assert meta==meta2 and [r['probabilities'] for r in out]==[r['probabilities'] for r in again]
    with pytest.raises(ValueError,match='TEST'):evaluate_calibration(val,cutoff,[row(100,.99,1)])
