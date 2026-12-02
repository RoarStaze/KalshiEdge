import numpy as np
import pytest

from kalshi_edge.bootstrap.platonic_v2 import (
    RegimeKeys, matched_coverage, paired_block_delta, run_experiment,
)


def test_regime_keys_recover_two_distinct_rotations():
    rng = np.random.default_rng(31)
    x = rng.normal(size=(600, 4))
    v = np.repeat([0., 1., 2.], 200)
    rotations = [np.linalg.qr(rng.normal(size=(4, 4)))[0] for _ in range(3)]
    y = np.concatenate([x[i*200:(i+1)*200] @ rotations[i] for i in range(3)])
    train = np.flatnonzero(np.arange(600) % 4 != 0)
    test = np.flatnonzero(np.arange(600) % 4 == 0)
    keys = RegimeKeys.fit(x[train], y[train], v[train])
    np.testing.assert_allclose(keys.transform(x[test], v[test]), y[test], atol=1e-9)


def test_sparse_regimes_fall_back_to_global_key():
    rng = np.random.default_rng(21)
    x = rng.normal(size=(100, 4))
    keys = RegimeKeys.fit(x, 2*x, np.ones(100))
    np.testing.assert_allclose(keys.transform(x, np.arange(100)), 2*x, atol=1e-9)


def test_matched_coverage_uses_exact_counts_and_stable_ties():
    y = np.array([1, 0, 1, 0])
    p = np.array([.9, .9, .5, .1])
    result = matched_coverage(y, p, .5)
    assert result["selected"] == 2
    assert result["accuracy"] == .5
    assert result["coverage"] == .5


def test_paired_block_delta_sign_and_identity():
    y = np.tile([0, 1], 100)
    p = np.where(y, .8, .2)
    q = np.full(len(y), .5)
    delta = paired_block_delta(y, p, q, block=20, resamples=100)
    assert delta["brier_gain"] > 0
    assert delta["ci_low"] > 0
    assert paired_block_delta(y, p, p, block=20, resamples=100)["brier_gain"] == 0


def test_v2_all_controls_use_identical_validation_cases():
    rng = np.random.default_rng(9)
    x = rng.normal(size=(600, 6))
    y = (x[:, 0] + x[:, 2] + rng.normal(size=600) > 0).astype(int)
    groups = {"momentum": [0, 1], "volatility": [2, 3], "market": [4, 5]}
    report = run_experiment(x, y, groups, volatility_col=2, seed=9, max_iter=30)
    assert report["status"] == "DEVELOPMENT_ONLY"
    assert report["promotion_allowed"] is False
    assert report["incumbent_compared"] is False
    assert report["lockbox_used"] is False
    assert set(report["pooled"]) == {
        "probability_ensemble", "aligned_mean", "adaptive_probability",
        "global_hybrid", "regime_hybrid", "regime_unaligned_hybrid", "tree_refit",
    }
    for name, row in report["pooled"].items():
        assert row["n"] == report["evaluated_markets"]
        assert 0 <= row["brier"] <= 1
        assert report["matched_coverage"][name]["0.40"]["selected"] == 72
    assert len(report["folds"]) == 3
    assert len(report["folds"][0]["optimizer"]) == 3


def test_rejects_nonfinite_and_bad_regime_input():
    with pytest.raises(ValueError):
        RegimeKeys.fit(np.ones((100, 4)), np.ones((100, 4)), np.full(100, np.nan))
