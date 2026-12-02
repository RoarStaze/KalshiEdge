import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v4 import (
    choose_gate, gate_metrics, exclusive_ablation, run_experiment, split_calibration,
)


def test_gate_fails_closed_if_no_reliable_threshold():
    y = np.tile([0, 1], 100)
    p = np.full(len(y), .9)
    assert choose_gate(y, p)["threshold"] is None
    assert gate_metrics(y, p, None)["qualified"] == 0


def test_gate_selects_maximum_coverage_with_reliability():
    y = np.tile([0, 1], 100)
    p = np.where(y, .95, .05)
    chosen = choose_gate(y, p)
    assert chosen["threshold"] == .69
    assert chosen["qualified"] == 200
    assert chosen["wilson_lower"] >= .90


def test_exclusive_ablation_preserves_shared_columns():
    groups = {"momentum": [0, 1], "volatility": [1, 2], "market": [3]}
    assert exclusive_ablation(groups, "momentum", 5) == [1, 2, 3, 4]


def test_calibration_split_embargo():
    a, b = split_calibration(np.arange(100))
    assert a[-1]+4 < b[0]
    assert len(a)+len(b) == 96


def test_v4_matched_chronology_and_deterministic_candidate_report():
    rng = np.random.default_rng(42)
    x = rng.normal(size=(600, 6))
    y = (x[:, 0]+x[:, 2]+rng.normal(size=len(x)) > 0).astype(int)
    groups = {"momentum": [0, 1], "volatility": [2, 3], "market": [4, 5]}
    report = run_experiment(x, y, groups, volatility_col=2, threads=1, rounds=12)
    assert report["evaluated_markets"] == 180
    assert report["promotion_allowed"] is False
    assert report["incumbent_compared"] is False
    assert report["lockbox_used"] is False
    assert set(report["pooled"]) == {
        "v3_baseline", "tuned_xgb", "seed_ensemble", "regime_blend",
        "drop_momentum", "drop_volatility", "drop_market",
    }
    assert len(report["folds"]) == 3
    for name, m in report["pooled"].items():
        assert m["n"] == 180
        assert 0 <= m["brier"] <= 1
        assert report["matched_coverage"][name]["0.40"]["selected"] == 72
        assert report["frozen_gate"][name]["qualified"] <= 180
    for fold in report["folds"]:
        assert len(fold["parameter_trials"]) == 5


def test_nonfinite_input_rejected():
    with pytest.raises(ValueError):
        run_experiment(np.full((600, 3), np.nan), np.zeros(600),
                       {"momentum": [0], "volatility": [1], "market": [2]},
                       volatility_col=1)
