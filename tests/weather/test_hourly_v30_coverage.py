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

def test_full_walkforward_scores_every_planned_pair_without_changing_v29():
    from kalshi_edge.weather.hourly_v29_walkforward import walkforward
    groups=[dict(meta=dict(city=city,lead_minutes=30),pairs=[sample(i) for i in range(200)])
            for city in ('chicago','miami')]
    def scorer(pairs,*,pool,city,lead,boundaries,audit):
        if city=='miami':
            return {'status':'INSUFFICIENT_EVIDENCE'}
        ts=boundaries[1]
        return {'status':'RESEARCH_SCORED','walkforward_rows':[
            dict(city=city,lead_minutes=lead,target_utc=r['target_utc'],outcome=r['outcome'],
                 probabilities={v:.5 for v in VERSIONS},v30_probability=.6)
            for r,p in pairs if datetime.fromisoformat(r['target_utc'])>=ts]}
    a=walkforward(groups,scorer)
    b=walkforward(groups,scorer,full_coverage=True)
    assert a['metrics']==b['metrics'] and a['scored_pairs']==b['scored_pairs']==100
    full=b['coverage_complete']
    assert full['planned_pairs']==full['scored_pairs']==200
    assert full['fallback_pairs']==100
    assert full['metrics']['unique_city_hours']==200
    assert set(full['metrics']['models'])==set((*VERSIONS,'V30'))
    confidence=b['confidence_audit']
    assert confidence['pairs']==200 and confidence['unique_city_hours']==200
    for version in ('V14','V24','V30'):
        m=confidence['models'][version]['thresholds']['0.50']
        assert m['qualified_pairs']==200
        assert m['accuracy']==pytest.approx(full['metrics']['models'][version]['accuracy'])
    decisions=b['single_decision_audit']
    assert decisions['available_city_hours']==200
    assert decisions['available_pairs']==200
    for version in ('V14','V24','V30'):
        m=decisions['models'][version]['0.50']
        assert m['decisions']==200 and m['coverage']==1.
        assert m['accuracy']==pytest.approx(full['metrics']['models'][version]['accuracy'])
