from datetime import datetime,timedelta,timezone
import pytest
from kalshi_edge.weather.hourly_v33_shadow_policy import (
    predict_policy, extract_policy, build_policy, save_policy, load_policy,
)
from kalshi_edge.weather.hourly_v29_walkforward import VERSIONS
T=datetime(2026,11,1,tzinfo=timezone.utc)

def sample(i):
    t=T+timedelta(hours=i)
    return dict(target_utc=t.isoformat(),asof=(t-timedelta(minutes=30)).isoformat(),
                checked_at=(t+timedelta(minutes=10)).isoformat(),current=50.,mean=50.,sigma=1.,p=.5,
                strike=50.,actual=52. if i%2 else 48.,outcome=i%2),dict(mean_f=50.,sigma_f=1.,v21_delta_f=0.,v23_obs_delta_f=None)

def test_sparse_policy_and_cutoff():
    r,p=sample(90); policy={'kind':'V14','selection_cutoff':(T+timedelta(hours=80)).isoformat()}
    assert predict_policy('chicago',30,r,p,policy)==.5
    assert predict_policy('chicago',30,dict(r,actual=999.,outcome=1),p,policy)==.5
    with pytest.raises(ValueError,match='CUTOFF'):
        predict_policy('chicago',30,*sample(70),policy)

def test_extract_and_replay_tendency():
    r,p=sample(90);p['v21_delta_f']=2.
    report={'status':'RESEARCH_SCORED','selected_weight':0.,
        'v20_regime':{'selected':'V19_BLEND','fit':{}},
        'v21_tendency':{'selected':'TENDENCY','fitted_weight':1.},
        'v23_fast':{'selected':'V21','fit':{}},
        'v24_residual':{'selected':'V23','fit':{}},
        'v25_distribution':{'selected':'V24','fit':{}},
        'v26_pooled':{'selected':'V25','fit':{}},
        'v27_nonlinear':{'selected':'V26','fit':{}},
        'v28_direct':{'selected':'V27','fit':{}},
        'v30_validation_policy':{'selected':'V24'}}
    policy=extract_policy(report,(T+timedelta(hours=80)).isoformat())
    assert predict_policy('chicago',30,r,p,policy)==pytest.approx(.9772498680518208)
    assert predict_policy('chicago',30,dict(r,actual=-999.,outcome=0),p,policy)==predict_policy('chicago',30,r,p,policy)
    assert predict_policy('chicago',30,r,dict(p,v21_delta_f=None),policy)==.5

def test_build_sparse_full_parity_and_integrity(tmp_path):
    groups=[dict(meta=dict(city='chicago',lead_minutes=30),pairs=[sample(i) for i in range(100)])]
    artifact=build_policy(groups,lambda *a,**kw:{},'a'*64)
    assert artifact['parity']['pairs']==20
    assert artifact['parity']['max_abs_probability_error']==0.
    assert artifact['policies']['chicago:30']['kind']=='V14'
    assert artifact['live_ready'] is False and artifact['real_orders_enabled'] is False
    out=tmp_path/'policy.json';save_policy(out,artifact)
    assert load_policy(out)==artifact
    out.write_text(out.read_text().replace('V14','V99'))
    with pytest.raises(ValueError,match='DIGEST'):load_policy(out)
