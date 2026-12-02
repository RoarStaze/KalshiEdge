import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v16 import (
    split_meta, correctness, rank_metrics, fixed_metrics, choose_cutoff,
    uncertainty_features, benchmark,
)


def test_partitions_are_disjoint_with_embargo():
    a,b,c=split_meta(np.arange(120))
    assert a[-1]+4<b[0]
    assert b[-1]+4<c[0]
    assert len(a)+len(b)+len(c)==112


def test_rank_does_not_reverse_direction():
    y=np.array([1,0,1,0])
    p=np.array([.8,.8,.2,.2])
    risk=np.array([.9,.1,.2,.8])
    assert np.array_equal(correctness(y,p),[1,0,0,1])
    assert rank_metrics(y,p,risk,.5)["accuracy"]==1.
    assert rank_metrics(y,p,np.maximum(p,1-p),.5)["accuracy"]==.5
    assert fixed_metrics(y,p,risk,.7)["correct"]==2
    with pytest.raises(ValueError):
        rank_metrics(y,p,risk*2,.5)


def test_fixed_gate_preserves_minimum_directional_confidence():
    y=np.ones(100,dtype=int)
    p=np.full(100,.6)
    score=np.ones(100)
    assert fixed_metrics(y,p,score,.9)["qualified"]==0
    assert choose_cutoff(y,p,score) is None
    p[:60]=.8
    assert choose_cutoff(y,p,score) is not None
    assert fixed_metrics(y,p,score,.9)["qualified"]==60


def test_features_are_row_local_and_directional():
    names=["btc_normalized_distance","btc_realized_vol_60s","kalshi_mid","kalshi_quote_available",
           "kalshi_last_trade_yes","kalshi_trade_available"]
    x=np.array([[.2,.0001,.8,1,.7,1],[-.2,.0001,.2,1,.3,1]])
    probs={k:np.array([.8,.2]) for k in ("global_blend","full_multi","incumbent_recent","selected_xgb","full_xgb","market_prior")}
    a=uncertainty_features(x,names,probs)
    assert np.isfinite(a).all()
    assert np.allclose(a[0:1],uncertainty_features(x[:1],names,{k:v[:1] for k,v in probs.items()}))


def test_walk_forward():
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
    assert result["matched_coverage"]["meta_disagreement"]["0.40"]["selected"]==144
    assert all(f["meta_fit"]>0 for f in result["folds"])
