import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v13 import opening_basis, reference_matrix, benchmark, component_ablation
from kalshi_edge.bootstrap.types import FeatureRow

def row(s,ts,**features):
    return FeatureRow(market_ticker="KXBTC15M-TEST",checkpoint_ts_ns=ts,
        label_yes=1,features={"seconds_remaining":float(s),"strike":100.,**features},
        source_max_ts_ns={"btc":ts})

def test_open_reference_recovered_and_alignment_checked():
    final=row(480,361_000_000_000,btc_close=102.)
    early=row(840,1_000_000_000,btc_close=101.,btc_return_60s=.01,
              btc_return_60s_available=1.)
    b,available=opening_basis(final,early)
    assert b==pytest.approx(0.)
    assert available==1.
    with pytest.raises(ValueError):
        opening_basis(final,early.model_copy(update={"checkpoint_ts_ns":2_000_000_000}))
    absent=early.model_copy(update={"features":{**early.features,"btc_return_60s_available":0.}})
    assert opening_basis(final,absent)==(0.,0.)

def test_reference_matrix_row_local():
    names=["btc_close","strike","btc_realized_vol_60s","kalshi_mid","kalshi_quote_available"]
    x=np.array([[101.,100.,.0001,.7,1.],[99.,100.,0.,0.,0.]])
    b=np.array([10.,0.])
    available=np.array([1.,0.])
    a=reference_matrix(x,names,b,available)
    assert np.isfinite(a).all()
    assert np.allclose(a[:1],reference_matrix(x[:1],names,b[:1],available[:1]))
    assert a[0,1]==10.
    assert a[1,1]==0.
    with pytest.raises(ValueError):
        reference_matrix(x,names,b,[1.,2.])

def test_ablation_renormalizes_only_active_weights():
    parts={"a":np.array([.2,.8]),"b":np.array([.6,.4]),"unused":np.array([.99,.99])}
    result=component_ablation(parts,{"a":.75,"b":.25,"unused":0.})
    assert np.allclose(result["full_raw"],[.3,.7])
    assert np.allclose(result["drop_a"],parts["b"])
    assert np.allclose(result["drop_b"],parts["a"])
    assert "drop_unused" not in result

def test_walk_forward_missing_continuous_targets():
    rng=np.random.default_rng(53)
    n=600
    z=rng.normal(size=n)
    names=["btc_close","strike","btc_realized_vol_60s","kalshi_mid","kalshi_quote_available"]
    x=np.column_stack((100*np.exp(z*.001),np.full(n,100.),np.full(n,.0001),
                       np.clip(.5+.15*z,.01,.99),np.ones(n)))
    y=(z+rng.normal(0,.6,n)>0).astype(int)
    b=rng.normal(size=n)
    late=x[:,0]*np.exp(rng.normal(0,.001,n))
    official=late*np.exp(b*.0001)
    official[::5]=np.nan
    result=benchmark(x,y,names,b,np.ones(n),official,late,rounds=8,threads=1)
    assert result["evaluated_markets"]==180
    assert result["promotion_allowed"] is False
    assert set(result["pooled"])=={"binary_xgb","reference_xgb","reference_proxy","learned_gap_xgb","tuned_reference"}
    assert result["matched_coverage"]["reference_xgb"]["0.40"]["selected"]==72
    assert all(f["gap_fit"]<f["fit"] for f in result["folds"])


def test_gap_training_sparse_and_empty_prefixes():
    from kalshi_edge.bootstrap.xgb_v13 import _fit_gap, _gap_predict
    x=np.arange(600,dtype=float).reshape(300,2)
    target=np.full(300,np.nan)
    target[100:160]=3.5
    target[200:]=999.
    model,count=_fit_gap(x,target,np.arange(100),1)
    assert count==0
    assert np.array_equal(_gap_predict(model,x[200:],1),np.zeros(100))
    model,count=_fit_gap(x,target,np.arange(200),1)
    assert count==60
    assert np.allclose(_gap_predict(model,x[200:],1),3.5)


def test_sparse_earliest_prefix_does_not_abort_benchmark():
    rng=np.random.default_rng(87)
    n=600
    z=rng.normal(size=n)
    names=["btc_close","strike","btc_realized_vol_60s","kalshi_mid","kalshi_quote_available"]
    x=np.column_stack((100*np.exp(z*.001),np.full(n,100.),np.full(n,.0001),
                       np.clip(.5+.15*z,.01,.99),np.ones(n)))
    y=(z+rng.normal(0,.6,n)>0).astype(int)
    late=x[:,0]*np.exp(rng.normal(0,.001,n))
    official=late*np.exp(z*.0001)
    official[:180]=np.nan
    result=benchmark(x,y,names,z,np.ones(n),official,late,rounds=8,threads=1)
    assert result["evaluated_markets"]==180
    assert result["pooled"]["learned_gap_xgb"]["n"]==180
    assert result["folds"][0]["gap_windows"][0]["mode"]=="ZERO_INSUFFICIENT_PAIRS"
    assert result["folds"][0]["gap_windows"][0]["pairs"]==0
    assert all(w["fit"]>=w["pairs"] for f in result["folds"] for w in f["gap_windows"])
