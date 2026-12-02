import numpy as np
import pytest
from kalshi_edge.bootstrap.xgb_v14 import market_training_rows, fit_weights, regime_weights, blend, benchmark

def test_market_weighted_checkpoints():
    x=np.arange(4*7*3,dtype=float).reshape(4,7,3)
    y=np.array([0,1,0,1])
    a,b,w=market_training_rows(x,y,np.array([0,2]),multi=True)
    assert np.array_equal(a,x[[0,2]].reshape(14,3))
    assert np.array_equal(b,np.repeat(y[[0,2]],7))
    assert np.allclose(w.reshape(2,7).sum(axis=1),1.)
    a,b,w=market_training_rows(x,y,np.array([1,3]),multi=False)
    assert np.array_equal(a,x[[1,3],-1])
    assert np.array_equal(w,np.ones(2))

def test_convex_weights_choose_best_component_and_never_extrapolate():
    y=np.tile([0,1],100)
    p=np.column_stack((.1+.8*y,.8-.6*y,np.full(len(y),.5)))
    w=fit_weights(y,p)
    assert np.all(w>=0) and np.isclose(w.sum(),1)
    assert w[0]>.95
    with pytest.raises(ValueError):
        fit_weights(y,p*2)

def test_sparse_regime_uses_global():
    y=np.tile([0,1],100)
    p=np.column_stack((.2+.6*y,.5+.3*y))
    z=np.zeros(200)
    z[:10]=2
    w=fit_weights(y,p)
    local=regime_weights(y,p,z,w,minimum=40)
    assert np.allclose(local[1],w)
    assert np.allclose(blend(p,z,local)[0],p[0]@w)

def test_walk_forward():
    rng=np.random.default_rng(71)
    n=1200
    z=rng.normal(size=(n,7))
    names=["btc_normalized_distance","btc_realized_vol_60s","kalshi_mid","kalshi_quote_available","kalshi_last_trade_yes","kalshi_trade_available"]
    p=np.clip(.5+.18*z,.01,.99)
    x=np.stack((z,np.full_like(z,.0001),p,np.ones_like(z),p,np.ones_like(z)),axis=-1)
    y=(z[:,-1]+rng.normal(size=n)>.0).astype(int)
    out=benchmark(x,y,names,threads=1,rounds=8,device="cpu")
    assert out["evaluated_markets"]==360
    assert not out["promotion_allowed"]
    assert set(out["pooled"])=={"logistic_control","tuned_logistic","multi_checkpoint_logistic","additive_logistic","binary_xgb","market_prior","global_blend","regime_blend"}
    assert all(f["multi_checkpoint_rows"]==7*f["fit"] for f in out["folds"])
    assert out["matched_coverage"]["regime_blend"]["0.40"]["selected"]==144
