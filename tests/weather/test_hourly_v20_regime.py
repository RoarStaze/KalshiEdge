"""V20 historical regime reliability: no outcomes in prediction features."""
import pytest
from kalshi_edge.weather.hourly_v20_regime import regime_key, fit_weights, weight_for

def pair(agree, outcome):
    row=dict(mean=51., current=50., sigma=1., p=.5, strike=51.,outcome=outcome)
    pred=dict(mean_f=52. if agree else 48.,sigma_f=.5)
    return row,pred

def test_regimes_learn_distinct_station_reliability():
    train=[pair(True,1)]*80+[pair(False,1)]*80
    w=fit_weights(train,.25)
    assert weight_for(*pair(True,0),w)>.5
    assert weight_for(*pair(False,0),w)<.2

def test_prediction_does_not_read_outcomes():
    w=fit_weights([pair(True,1)]*80+[pair(False,1)]*80,.25)
    r,p=pair(True,1)
    assert weight_for(r,p,w)==weight_for({**r,'outcome':0,'actual':999},p,w)

def test_sparse_regime_falls_back_to_prior():
    w=fit_weights([pair(True,1)]*80+[pair(False,1)]*5,.25)
    assert weight_for(*pair(False,0),w)==.25

def test_invalid_prior_and_nonfinite_input_fail_closed():
    with pytest.raises(ValueError): fit_weights([],float('nan'))
    r,p=pair(True,1); p['mean_f']=float('nan')
    with pytest.raises(ValueError): regime_key(r,p)
