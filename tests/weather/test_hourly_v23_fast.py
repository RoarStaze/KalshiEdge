from datetime import datetime,timedelta,timezone
import pytest
from kalshi_edge.weather.hourly_v23_fast import observed_delta, fit_fast, forecast_fast, write_pairs, read_pairs
T=datetime(2026,11,28,12,tzinfo=timezone.utc)
def fixture():
    asof=T-timedelta(minutes=30)
    ids=('KAAA1M','KBBB1M','KCCC1M')
    obs={sid:[dict(event=(asof-timedelta(minutes=10)).isoformat(),received=asof.isoformat(),temp_f=51.),dict(event=(asof-timedelta(minutes=40)).isoformat(),received=(asof-timedelta(minutes=30)).isoformat(),temp_f=49.)] for sid in ids}
    return dict(asof=asof.isoformat(),target=T.isoformat(),observations=obs),dict(zip(ids,(.5,.3,.2)))
def test_observation_tendency_and_future_rejection():
    e,w=fixture(); anchor=T-timedelta(minutes=40)
    assert observed_delta(e,w,anchor)==pytest.approx(4*40/60)
    e['observations']['KAAA1M'][0]['received']=T.isoformat()
    with pytest.raises(ValueError,match='CHRONOLOGY'): observed_delta(e,w,anchor)
def test_sparse_observations_are_unavailable():
    e,w=fixture();e['observations']={'KCCC1M':e['observations']['KCCC1M']}
    assert observed_delta(e,w,T-timedelta(minutes=40)) is None
def test_fast_fit_and_prediction_ignore_future_labels():
    row=dict(current=50.,mean=49.,sigma=1.,p=.2,strike=51.,outcome=1)
    pred=dict(v21_delta_f=1.,v23_obs_delta_f=2.)
    fit=fit_fast([(row,pred,row)]*60)
    assert fit['weight']>0
    result=forecast_fast(row,pred,row,fit)
    assert result['p']>row['p']
    assert forecast_fast(dict(row,outcome=0),pred,row,fit)['p']==result['p']
    assert forecast_fast(row,{},row,fit)==row
    assert fit_fast([(row,pred,row)]*12)['weight']==0

def test_cache_identity_and_integrity(tmp_path):
    path=tmp_path/'pairs.json'; identity={'days':90}
    payload={'groups':[]}
    write_pairs(path,identity,payload)
    assert read_pairs(path,identity)==payload
    with pytest.raises(ValueError): read_pairs(path,{'days':91})
    path.write_text(path.read_text().replace('groups','other'))
    with pytest.raises(ValueError): read_pairs(path,identity)
