import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v5_historical import (
    development_count, reserved_rows, compare_probabilities, replay_frozen,
)
from kalshi_edge.bootstrap.types import FeatureRow


def row(i):
    return FeatureRow(market_ticker=f"KXBTC15M-{i}",market_date="2026-01-01",
                      split_group_id=f"KXBTC15M-{i}",checkpoint_ts_ns=(i+1)*900_000_000_000,
                      label_yes=i%2,features={"seconds_remaining":480.,"btc_distance":float(i)},
                      source_max_ts_ns={"binance":(i+1)*900_000_000_000})


def test_reconstruct_development_count_from_exact_freeze_split():
    assert development_count(dict(fit_markets=17447,tune_markets=2488,
                                  calibration_markets=2490,gate_markets=2490)) == 24927
    with pytest.raises(ValueError):
        development_count(dict(fit_markets=17447,tune_markets=2487,
                               calibration_markets=2490,gate_markets=2490))


def test_reserved_rows_exclude_fit_and_protected_markets():
    rows=[row(i) for i in range(10)]
    tail=reserved_rows(rows,development_n=5,consumed_end_ns=8*900_000_000_000)
    assert [r.market_ticker for r in tail]==["KXBTC15M-5","KXBTC15M-6","KXBTC15M-7"]


def test_duplicate_rows_refused():
    with pytest.raises(ValueError):
        reserved_rows([row(0),row(0),row(1)],development_n=1,consumed_end_ns=10**15)


def test_comparison_uses_same_labels_and_distinguishes_gate():
    y=np.array([0,1,0,1])
    p=np.array([.05,.95,.4,.6])
    q=np.array([.2,.8,.7,.7])
    result=compare_probabilities(y,p,q,threshold=.9)
    assert result["candidate_frozen_gate"]["qualified"]==2
    assert result["incumbent_common_69_gate"]["qualified"]==4
    assert result["paired_brier"]["brier_gain"]>0
    assert result["promotion_allowed"] is False


def test_replay_applies_calibration_without_claiming_prospective():
    class Booster:
        def inplace_predict(self,x):
            return np.full(len(x),.8)
    class Frozen:
        metadata={"feature_names":["btc_distance"],"calibration_slope":1.,
                  "calibration_intercept":0.}
        booster=Booster()
    assert np.allclose(replay_frozen(Frozen(),[row(0),row(1)]),[.8,.8])
