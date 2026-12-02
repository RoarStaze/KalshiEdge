import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v17 import NS, path_features, preceding_context, benchmark

NAMES=["kalshi_mid","kalshi_quote_available","kalshi_last_trade_yes","kalshi_trade_available",
       "btc_normalized_distance","btc_distance_bps","kalshi_spread"]

def paths(n):
    x=np.zeros((n,7,len(NAMES)))
    x[:,:,0]=np.linspace(.3,.7,7)
    x[:,:,1]=1
    x[:,:,2]=.5
    x[:,:,3]=1
    x[:,:,4]=np.linspace(-1,1,7)
    x[:,:,5]=np.linspace(-5,5,7)
    x[:,:,6]=.02
    return x

def test_paths_are_row_local_and_use_only_available_probability():
    x=paths(2)
    a,names=path_features(x,NAMES)
    assert a[0,names.index("path_net")]==pytest.approx(.4)
    assert a[0,names.index("path_efficiency")]==pytest.approx(1.)
    x[1,:,:]=0
    b,_=path_features(x,NAMES)
    assert np.array_equal(a[0],b[0])
    assert b[1,names.index("path_coverage")]==0.
    assert b[1,names.index("path_net")]==0.
    assert np.isfinite(b).all()

def test_missing_step_does_not_create_adjacent_movement():
    x=paths(1)
    x[0,3,1]=x[0,3,3]=0
    a,names=path_features(x,NAMES)
    assert a[0,names.index("path_adjacent_fraction")]==pytest.approx(4/6)
    assert a[0,names.index("path_net")]==pytest.approx(.4)
    assert a[0,names.index("path_efficiency")]==0.

def test_preceding_settlement_requires_explicit_earlier_availability():
    t=np.arange(10,dtype=np.int64)*900*NS+1000*NS
    x=paths(10)
    y=np.arange(10)%2
    available=t+480*NS+60*NS
    available[2]=t[3]+NS
    c,names=preceding_context(x,NAMES,t,y,available)
    k=names.index("lag1_result_available")
    assert c[0,k]==0 and c[3,k]==0 and c[4,k]==1
    assert c[4,names.index("lag1_result_signed")]==1
    yy=y.copy()
    yy[3:]=1-yy[3:]
    cc,_=preceding_context(x,NAMES,t,yy,available)
    assert np.array_equal(c[:4],cc[:4])
    # A missing 15m market is not silently replaced by a more distant one.
    c2,_=preceding_context(x[[0,2]],NAMES,t[[0,2]],y[[0,2]],available[[0,2]])
    assert c2[1,names.index("lag1_present")]==0

def test_benchmark_paired():
    rng=np.random.default_rng(17)
    n=600
    x=paths(n)
    z=rng.normal(size=(n,7))
    x[:,:,0]=np.clip(.5+.15*z,.01,.99)
    x[:,:,4]=z
    y=(z[:,-1]+rng.normal(size=n)>0).astype(int)
    t=np.arange(n,dtype=np.int64)*900*NS+1000*NS
    a=t+540*NS
    out=benchmark(x,y,NAMES,t,a,rounds=8,threads=1,device="cpu")
    assert out["evaluated_markets"]==180
    assert out["promotion_allowed"] is False
    assert set(out["pooled"])=={"snapshot_xgb","path_xgb","context_xgb","full_xgb","path_logistic","tuned"}
    assert out["matched_coverage"]["path_xgb"]["0.40"]["selected"]==72
