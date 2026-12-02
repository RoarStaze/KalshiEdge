import warnings

import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v15 import StableScaler, market_weights, select_columns, benchmark


def test_weighted_constant_columns_are_finite_without_warnings():
    x=np.column_stack((np.arange(1000,dtype=float),np.full(1000,1e8),np.full(1000,.0001)))
    w=np.full(1000,1/7)
    with warnings.catch_warnings():
        warnings.simplefilter("error",RuntimeWarning)
        s=StableScaler().fit(x,w)
        z=s.transform(x)
    assert np.isfinite(z).all()
    assert np.array_equal(z[:,1:],np.zeros((1000,2)))
    assert np.isclose(np.average(z[:,0]**2,weights=w),1.)


def test_recency_weights_preserve_market_weight_and_order():
    idx=np.arange(100)
    w=market_weights(idx,half_life=20)
    assert np.isclose(w.sum(),100)
    assert np.all(np.diff(w)>0)
    assert np.isclose(w[-21]/w[-1],.5)
    assert np.array_equal(market_weights(idx,half_life=None),np.ones(100))
    with pytest.raises(ValueError):
        market_weights(idx[::-1],half_life=20)


def test_selection_rejects_redundant_and_constant_features():
    rng=np.random.default_rng(31)
    signal=rng.normal(size=500)
    x=np.column_stack((signal,signal,np.ones(500),rng.normal(size=500)))
    y=(signal>0).astype(int)
    cols=select_columns(x,y,3)
    assert cols[0]==0
    assert 1 not in cols and 2 not in cols
    assert set(cols)=={0,3}


def test_chronological_benchmark():
    rng=np.random.default_rng(15)
    n=1200
    z=rng.normal(size=(n,7))
    p=np.clip(.5+.2*z,.01,.99)
    x=np.stack((z,np.full_like(z,.0001),p,np.ones_like(z),p,np.ones_like(z),rng.normal(size=z.shape)),axis=-1)
    names=["btc_normalized_distance","btc_realized_vol_60s","kalshi_mid","kalshi_quote_available",
           "kalshi_last_trade_yes","kalshi_trade_available","noise"]
    y=(z[:,-1]+rng.normal(size=n)>0).astype(int)
    result=benchmark(x,y,names,names[:3],threads=1,rounds=8,device="cpu")
    assert result["evaluated_markets"]==360
    assert not result["promotion_allowed"]
    assert set(result["pooled"])=={"full_snapshot","full_multi","incumbent_snapshot","incumbent_multi",
        "incumbent_recent","selected_multi","selected_xgb","full_xgb","market_prior","global_blend","regime_blend"}
    assert all(f["fit"]*7==f["multi_rows"] for f in result["folds"])
    assert all(set(f["selected_features"]).issubset(names) for f in result["folds"])
    assert result["matched_coverage"]["global_blend"]["0.40"]["selected"]==144
