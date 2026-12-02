import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v10 import build_threshold_training, run_experiment
from kalshi_edge.bootstrap.xgb_v9 import select_target_source


def test_official_only_never_substitutes_proxy():
    official=np.array([100.,np.nan,102.])
    proxy=np.array([101.,103.,104.])
    selected,source=select_target_source(official,proxy,np.array([0,1]),official_only=True)
    assert source=="KALSHI_ARCHIVED_EXPIRATION_VALUE"
    assert np.isnan(selected[1])
    assert selected[0]==100.


def test_threshold_training_preserves_binary_and_masks_missing_prices():
    x=np.array([[1.,2.],[3.,4.],[5.,6.]])
    y=np.array([1,0,1])
    target=np.array([.5,np.nan,-.5])
    z=np.array([.2,.3,-.6])
    xx,yy,weights=build_threshold_training(x,y,target,z,auxiliary_weight=.5)
    assert np.array_equal(xx[:3,:-1],x)
    assert np.array_equal(xx[:3,-1],z)
    assert np.array_equal(yy[:3],y)
    assert np.all(weights[:3]==1.)
    assert len(xx)==3+2*9
    assert np.isclose(weights[3:].sum(),1.)
    assert not np.any(xx[3:,0]==3.)
    assert np.array_equal(yy[3:],np.repeat(target[[0,2]],9)>xx[3:,-1])


def test_invalid_auxiliary_weight():
    with pytest.raises(ValueError):
        build_threshold_training(np.ones((2,1)),[0,1],[1.,np.nan],[0.,0.],auxiliary_weight=-1.)


def test_walk_forward_retains_missing_target_binary_cases():
    rng=np.random.default_rng(31)
    n=600
    signal=rng.normal(size=n)
    future=signal+rng.normal(0,.6,n)
    x=np.column_stack([signal,np.full(n,100000.),np.full(n,100000.),np.full(n,.0001)])
    names=["signal","btc_close","strike","btc_realized_vol_60s"]
    y=(future>=0).astype(int)
    price=100000.*np.exp(future*.0001)
    price[::5]=np.nan
    result=run_experiment(x,y,price,names,rounds=8,threads=1)
    assert result["evaluated_markets"]==180
    assert result["promotion_allowed"] is False
    assert result["pooled"]["joint_cdf"]["n"]==180
    assert result["pooled"]["binary_xgb"]["n"]==180
    assert result["distribution_diagnostics"]["target_count"]==144
    assert result["matched_coverage"]["joint_cdf"]["0.40"]["selected"]==72
    for fold in result["folds"]:
        assert fold["continuous_fit"]<fold["binary_fit"]
        assert fold["continuous_fit"]>=.7*fold["binary_fit"]
        assert fold["monotonicity_violations"]==0
