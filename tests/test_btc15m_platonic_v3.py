import numpy as np
import pytest

from kalshi_edge.bootstrap.platonic_v3 import (
    OffsetCorrection, split_fusion, ranked_accuracy, run_experiment,
)


def test_residual_correction_learns_signal_missing_from_baseline():
    rng = np.random.default_rng(12)
    x = rng.normal(size=(1600, 1))
    y = (x[:, 0] > 0).astype(int)
    base = np.full(len(y), .5)
    model = OffsetCorrection.fit(base[:1000], x[:1000], y[:1000])
    p = model.predict(base[1000:], x[1000:])
    assert np.mean((p-y[1000:])**2) < .25
    assert np.all(np.abs(np.log(p/(1-p))) <= .75000001)


def test_residual_validates_probability_and_shape():
    with pytest.raises(ValueError):
        OffsetCorrection.fit([.5, np.nan], [[1], [2]], [0, 1])


def test_anchor_and_residual_are_chronologically_separated():
    anchors, residual = split_fusion(np.arange(100))
    assert anchors[-1]+4 < residual[0]
    assert len(anchors) + len(residual) == 96
    with pytest.raises(ValueError):
        split_fusion(np.arange(30))


def test_risk_ranked_accuracy_has_exact_count():
    y = np.array([0, 0, 1, 1])
    p = np.array([.9, .2, .7, .4])
    risk = np.array([.9, .1, .2, .8])
    assert ranked_accuracy(y, p, risk, .5) == {
        "selected": 2, "coverage": .5, "accuracy": 1.,
    }


def test_v3_paired_models_and_error_risk():
    rng = np.random.default_rng(42)
    x = rng.normal(size=(600, 6))
    y = (x[:, 0]+x[:, 2]+rng.normal(size=len(x)) > 0).astype(int)
    groups = {"momentum": [0, 1], "volatility": [2, 3], "market": [4, 5]}
    report = run_experiment(x, y, groups, max_iter=12, seeds=(10, 20), threads=1)
    assert report["status"] == "DEVELOPMENT_ONLY"
    assert report["lockbox_used"] is False
    assert report["promotion_allowed"] is False
    assert report["incumbent_compared"] is False
    assert set(report["pooled"]) == {
        "hist_tree", "xgb_tree", "tree_blend", "tree_residual",
        "probability_residual", "raw_latent_residual", "aligned_latent_residual",
    }
    for name, metrics in report["pooled"].items():
        assert metrics["n"] == 180
        assert 0 <= metrics["brier"] <= 1
        assert report["matched_coverage"][name]["0.40"]["selected"] == 72
    assert report["risk"]["matched_coverage"]["0.40"]["selected"] == 72
    assert len(report["folds"][0]["optimizer"]) == 6
