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



@pytest.mark.parametrize("prior_end,expected", [(799, 640), (749, 600), (None, 640)])
def test_historical_loader_does_not_require_fresh_lockbox(tmp_path, prior_end, expected):
    import json
    import pyarrow as pa
    import pyarrow.parquet as pq
    from kalshi_edge.bootstrap.platonic import load_development
    from kalshi_edge.bootstrap.provenance import sha256_file

    # 800 unique chronological markets, a single 480s row per group.
    tickers = [f"KXBTC15M-{i:04d}" for i in range(800)]
    times = [(i + 1) * 900_000_000_000 for i in range(800)]
    names = ["seconds_remaining", "btc_return_5s", "btc_realized_vol_60s", "kalshi_mid"]
    path = tmp_path / "derived" / "features.parquet"
    path.parent.mkdir()
    pq.write_table(pa.table({
        "market_ticker": tickers, "split_group_id": tickers,
        "market_date": ["2026-01-01"] * 800, "checkpoint_ts_ns": times,
        "label_yes": [i % 2 for i in range(800)], "seconds_remaining": [480.] * 800,
        "btc_return_5s": [float(i) for i in range(800)],
        "btc_realized_vol_60s": [0.1] * 800, "kalshi_mid": [0.5] * 800,
        "source_ts__binance": times,
    }), path)
    digest = sha256_file(path)
    manifest = tmp_path / "manifests" / "dataset" / "features.parquet.manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"sha256": digest, "byte_count": path.stat().st_size,
        "metadata": {"schema_version": 5, "feature_names": names}}))
    (path.parent / "features.provenance.json").write_text(json.dumps({
        "dataset_sha256": digest, "inputs": []}))
    if prior_end is not None:
        reports = tmp_path / "reports"
        reports.mkdir()
        (reports / "evaluation-test.json").write_text(json.dumps({
            "lockbox_start_ts_ns": times[0], "lockbox_end_ts_ns": times[prior_end]}))
    x, y, groups, actual = load_development(tmp_path)
    assert actual == digest
    assert len(x) == len(y) == expected
    np.testing.assert_array_equal(x[:, 1], np.arange(expected))
    # Research never changes the production freshness guard.
    if prior_end == 799:
        from kalshi_edge.bootstrap.training import _verified_context, TrainingError
        with pytest.raises(TrainingError, match="genuinely new markets"):
            _verified_context(tmp_path)
    # Tampering must remain a hard failure.
    with path.open("ab") as stream:
        stream.write(b"tampered")
    from kalshi_edge.bootstrap.training import TrainingError
    with pytest.raises(TrainingError, match="manifest verification"):
        load_development(tmp_path)
