import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v9 import (
    verified_expiration, distribution_probabilities, run_experiment,
)
from kalshi_edge.bootstrap.types import FeatureRow


def test_expiration_not_contract_payout():
    row=FeatureRow(market_ticker="KXBTC15M-TEST",checkpoint_ts_ns=1000000000,
        label_yes=1,features={"strike":100000.,"btc_close":100010.,"seconds_remaining":480.},
        source_max_ts_ns={})
    market={"ticker":row.market_ticker,"floor_strike":100000.,"strike_type":"greater_or_equal",
            "result":"yes","settlement_value_dollars":"1.0000",
            "open_time":"1969-12-31T23:53:01+00:00",
            "close_time":"1970-01-01T00:08:01+00:00",
            "expiration_value":"100025.00"}
    assert verified_expiration(market,row)==100025.
    with pytest.raises(ValueError):
        verified_expiration({**market,"expiration_value":"1.00"},row)
    with pytest.raises(ValueError):
        verified_expiration({**market,"expiration_value":"99999.00"},row)
    with pytest.raises(ValueError):
        verified_expiration({**market,"expiration_value":""},row)


def test_probability_monotone_in_strike_and_crossing_quantiles():
    quantiles=np.tile([-2.,-1.,0.,1.,2.],(5,1))
    z=np.array([-4.,-1.,0.,1.,4.])
    p=distribution_probabilities(quantiles,z)
    assert set(p)=={"quantile_cdf","gaussian","student_t"}
    for v in p.values():
        assert np.all(np.diff(v)<0)
        assert v[2]==pytest.approx(.5)
        assert np.all((v>=0)&(v<=1))
    crossed=distribution_probabilities(quantiles[:,::-1],z)
    for k in p:
        assert np.allclose(p[k],crossed[k])


def test_chronological_distribution_benchmark():
    rng=np.random.default_rng(5)
    n=600
    signal=rng.normal(size=n)
    future=signal+rng.normal(0,.6,n)
    x=np.column_stack([signal,np.full(n,100000.),np.full(n,100000.),np.full(n,.0001)])
    names=["signal","btc_close","strike","btc_realized_vol_60s"]
    y=(future>=0).astype(int)
    price=100000.*np.exp(future*.0001)
    result=run_experiment(x,y,price,names,rounds=8,threads=1)
    assert result["evaluated_markets"]==180
    assert result["promotion_allowed"] is False
    assert result["pooled"]["quantile_cdf"]["n"]==180
    assert result["matched_coverage"]["student_t"]["0.40"]["selected"]==72
    assert result["distribution_diagnostics"]["pinball_loss"]>=0
    assert len(result["folds"])==3
