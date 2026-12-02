import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v8 import (
    REQUIRED, augment, fit_candidates, score_candidates, benchmark,
)


def data(n=600):
    rng=np.random.default_rng(42)
    names=list(REQUIRED)
    x=np.zeros((n,len(names)))
    def put(key,value):
        x[:,names.index(key)]=value
    for name in names:
        if name.endswith("_available"):
            put(name,1.)
        elif "realized_vol" in name:
            put(name,.0001)
        elif "base_volume" in name:
            put(name,10.)
        elif "return_" in name:
            put(name,rng.normal(0,.0004,n))
    z=rng.normal(size=n)
    put("btc_close",100000.+z*30.)
    put("strike",100000.)
    put("seconds_remaining",480.)
    put("kalshi_mid",.5)
    put("btc_taker_buy_imbalance_15s",np.clip(z,-1.,1.))
    return x,(z>0).astype(int),names


def test_transform_is_row_local_and_handles_zero_volatility():
    x,y,names=data(12)
    x[0,names.index("btc_realized_vol_60s")]=0.
    a,groups=augment(x,names)
    single,single_groups=augment(x[:1],names)
    assert np.isfinite(a).all()
    assert np.allclose(single,a[:1])
    assert groups==single_groups
    assert set(groups)=={"momentum","strike","flow"}
    assert len(set().union(*map(set,groups.values())))==a.shape[1]-x.shape[1]


def test_missing_required_column_and_nonfinite_refused():
    x,y,names=data(12)
    with pytest.raises(ValueError):
        augment(x[:,1:],names[1:])
    x[0,0]=np.nan
    with pytest.raises(ValueError):
        augment(x,names)


def test_feature_ablation_preserves_original_columns():
    x,y,names=data()
    models=fit_candidates(x,y,names,config={"n_estimators":8,"max_depth":2},
                          threads=1)
    assert len(models)==5
    assert models["raw_xgb"].columns==tuple(range(x.shape[1]))
    assert len(models["full_xgb"].columns)>len(models["drop_flow"].columns)>x.shape[1]
    p=score_candidates(models,x[-60:],names)
    assert all(v.shape==(60,) and np.isfinite(v).all() and np.all((v>=0)&(v<=1)) for v in p.values())


def test_walk_forward_paired_evaluation():
    x,y,names=data()
    result=benchmark(x,y,names,config={"n_estimators":8,"max_depth":2},threads=1)
    assert result["evaluated_markets"]==180
    assert result["promotion_allowed"] is False
    assert result["pooled"]["full_xgb"]["n"]==180
    assert len(result["folds"])==3
    assert result["matched_coverage"]["full_xgb"]["0.40"]["selected"]==72
