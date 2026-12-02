import numpy as np
import pytest

from kalshi_edge.bootstrap.platonic import fit_key, research_folds, run_experiment


def test_recovers_scaled_orthogonal_map():
    rng = np.random.default_rng(7)
    x = rng.normal(size=(200, 8))
    q, _ = np.linalg.qr(rng.normal(size=(8, 8)))
    y = 2.5 * x @ q
    key = fit_key(x[:150], y[:150])
    np.testing.assert_allclose(key.transform(x[150:]), y[150:], atol=1e-10)


def test_rejects_invalid_anchor_pairs():
    with pytest.raises(ValueError):
        fit_key(np.zeros((20, 4)), np.zeros((20, 4)))
    with pytest.raises(ValueError):
        fit_key(np.ones((20, 4)), np.ones((19, 4)))


def test_folds_are_chronological_and_embargoed():
    for encoder, fusion, calibration, validation in research_folds(600):
        assert encoder[-1] + 1 < fusion[0]
        assert fusion[-1] + 1 < calibration[0]
        assert calibration[-1] + 1 < validation[0]
    with pytest.raises(ValueError):
        research_folds(50)


def test_synthetic_comparison_has_matched_predictions():
    rng = np.random.default_rng(7)
    x = rng.normal(size=(600, 6))
    y = (x[:, 0] + x[:, 2] + rng.normal(size=600) > 0).astype(int)
    report = run_experiment(
        x, y, {"momentum": [0, 1], "volatility": [2, 3], "market": [4, 5]},
        seed=7,
    )
    assert report["status"] == "DEVELOPMENT_ONLY"
    assert report["lockbox_used"] is False
    assert set(report["pooled"]) == {
        "full_mlp", "probability_ensemble", "unaligned_mean",
        "aligned_mean", "unaligned_concat", "aligned_swap",
    }
    for metrics in report["pooled"].values():
        assert metrics["n"] == report["evaluated_markets"]
        assert 0 <= metrics["brier"] <= 1
        assert 0 <= metrics["coverage"] <= 1
