import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v7 import feature_matrix, run_experiment
from kalshi_edge.bootstrap.platonic import _logit


def test_market_features_preserve_missing_quote_indicator():
    p=np.array([.8,.3])
    q=np.array([.7,.4])
    x,names=feature_matrix(p,q,np.array([.6,np.nan]),np.array([.7,np.nan]),
                          np.array([.001,.002]),np.array([2.,-1.]),np.array([.1,-.2]))
    assert np.isfinite(x).all()
    assert x[0,names.index("quote_available")]==1
    assert x[1,names.index("quote_available")]==0
    assert x[1,names.index("market_logit_gap")]==0


def test_chronological_residuals_and_costs():
    rng=np.random.default_rng(4)
    n=600
    q=np.full(n,.5)
    p=np.full(n,.5)
    z=rng.normal(size=n)
    y=(z>0).astype(int)
    result=run_experiment(y,p,q,np.arange(n)*900_000_000_000+1,
        bid=np.full(n,.45),ask=np.full(n,.55),volatility=np.abs(z),
        distance=z,flow=np.zeros(n),issued=np.ones(n,dtype=bool))
    assert result["evaluated_markets"]==300
    assert result["promotion_allowed"] is False
    assert result["pooled"]["market_btc_residual"]["brier"]<result["pooled"]["incumbent"]["brier"]
    assert result["matched_coverage"]["market_btc_residual"]["0.40"]["selected"]==120
    assert result["quote_proxy"]["incumbent_actual"]["priced"]==300
    assert len(result["folds"])==3
    for fold in result["folds"]:
        assert fold["max_logit_correction"]["market_btc_residual"]<=.7500001


def test_invalid_causal_features_rejected():
    with pytest.raises(ValueError):
        feature_matrix([.5],[.5],[.4],[.6],[np.nan],[0.],[0.])


def test_reject_nonchronological_market_times():
    n=400
    a=np.full(n,.5)
    with pytest.raises(ValueError):
        run_experiment(np.arange(n)%2,a,a,np.ones(n),bid=a,ask=a,
            volatility=a,distance=a,flow=a,issued=np.zeros(n,dtype=bool))
