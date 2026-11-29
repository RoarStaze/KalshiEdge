from datetime import datetime,timedelta,timezone
import pytest
from kalshi_edge.weather.hourly_v30_coverage import complete_rows, choose_blend
from kalshi_edge.weather.hourly_v29_walkforward import VERSIONS, summarize
T=datetime(2026,9,1,tzinfo=timezone.utc)

def sample(i, lead=30):
    t=T+timedelta(hours=i); lamp=2. if i%2 else -2.
    r=dict(target_utc=t.isoformat(),asof=(t-timedelta(minutes=lead)).isoformat(),checked_at=(t+timedelta(minutes=10)).isoformat(),current=50.,mean=50.,sigma=1.,p=.5,strike=50.,actual=50.+lamp,outcome=int(lamp>0))
    return r,dict(mean_f=50.,v21_delta_f=lamp,v23_obs_delta_f=lamp)

def test_sparse_pool_uses_earlier_validation_and_keeps_all_rows():
    pool=[('chicago',30,*sample(i)) for i in range(90)]
    groups=[dict(meta=dict(city='miami',lead_minutes=30),pairs=[sample(i) for i in range(90,170)])]
    vs,ts,tc,sc=T+timedelta(hours=90),T+timedelta(hours=140),T+timedelta(hours=90,minutes=-30),T+timedelta(hours=140,minutes=-30)
    rows,meta=complete_rows(groups,pool,(vs,ts,tc,sc),None,[],VERSIONS,summarize)
    assert len(rows)==30 and meta['fallback_pairs']==30
    assert meta['sparse_selected']=='POOLED_RIDGE'
    assert all((r['probabilities']['V30']>=.5)==bool(r['outcome']) for r in rows)
    assert all(r['probabilities']['V24']==.5 for r in rows)
    changed=[dict(meta=groups[0]['meta'],pairs=[(dict(r,actual=100.,outcome=1-r['outcome']) if i>=50 else r,p) for i,(r,p) in enumerate(groups[0]['pairs'])])]
    rows2,meta2=complete_rows(changed,pool,(vs,ts,tc,sc),None,[],VERSIONS,summarize)
    assert meta2==meta
    assert [r['probabilities'] for r in rows]==[r['probabilities'] for r in rows2]

def test_sparse_no_evidence_falls_back_and_existing_rows_retained():
    groups=[dict(meta=dict(city='miami',lead_minutes=30),pairs=[sample(i) for i in range(20)])]
    vs,ts,tc,sc=T,T+timedelta(hours=10),T-timedelta(minutes=30),T+timedelta(hours=9,minutes=30)
    r,_=sample(10); old=dict(city='miami',lead_minutes=30,target_utc=r['target_utc'],outcome=r['outcome'],probabilities={v:.6 for v in VERSIONS},v30_probability=.7)
    # A scored group must cover its entire test window.
    with pytest.raises(ValueError,match='PARTIAL'):
        complete_rows(groups,[],(vs,ts,tc,sc),None,[old],VERSIONS,summarize)
    rows,meta=complete_rows(groups,[],(vs,ts,tc,sc),None,[],VERSIONS,summarize)
    assert len(rows)==10 and meta['sparse_selected']=='V14'
    assert all(r['probabilities']['V30']==.5 for r in rows)

def test_blend_gate_is_conservative():
    base=dict(brier=.2,log_loss=.6,accuracy=.7)
    assert choose_blend(base,dict(brier=.19,log_loss=.55,accuracy=.7))
    assert not choose_blend(base,dict(brier=.199,log_loss=.55,accuracy=.7))
    assert not choose_blend(base,dict(brier=.19,log_loss=.55,accuracy=.69))
