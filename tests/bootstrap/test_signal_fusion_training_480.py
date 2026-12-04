"""Synthetic-only local fit verification; never interprets fixtures as trading skill."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from kalshi_edge.bootstrap import live, signal_fusion_480 as sf


def _rows(*, perfect_base: bool) -> list[sf._Example]:
    rows = []
    first = 1_800_000_000_000_000_000
    for i in range(600):
        # Chronological deterministic class alternation; no random split.
        actual = int(i % 4 in (0, 1))
        positive = 1 if actual else -1
        model_p = (.99 if actual else .01) if perfect_base else (.51 if actual else .49)
        features = {
            "brti_distance_to_strike_bps": 25.0 * positive,
            "brti_binance_gap_bps": 1.2 * positive,
            "btc_return_15s": .001 * positive,
            "btc_return_15s_available": 1.,
            "btc_return_60s": .0015 * positive,
            "btc_return_60s_available": 1.,
            "btc_taker_buy_imbalance_60s": .6 * positive,
            "btc_base_volume_60s": 40.,
            "kalshi_yes_taker_imbalance_60s": .5 * positive,
        }
        vector = sf.build_signal_vector(model_p, features, risk_z=2.5)
        assert vector is not None
        ts = first + i * 900 * sf.NS if hasattr(sf, "NS") else first + i * 900_000_000_000
        rows.append(sf._Example(
            ticker=f"KXBTC15M-TEST-{i}",
            checkpoint_ts_ns=ts,
            fetched_ts_ns=ts + 600_000_000_000,
            probability=model_p,
            risk_z=2.5,
            vector=vector,
            actual_yes=actual,
        ))
    return rows


def _monkeypatch_snapshot_source(monkeypatch, rows):
    model_hash = "a" * 64
    monkeypatch.setattr(live, "load_default_bundle", lambda root: SimpleNamespace(bundle_sha256=model_hash))
    monkeypatch.setattr(sf, "_verified_examples", lambda root, sha: (
        rows,
        {"same_model_finals": len(rows), "eligible": len(rows), "missing_or_invalid": 0},
    ))
    return model_hash


def test_local_fitting_actually_persists_frozen_coefficients_after_paired_holdout(monkeypatch, tmp_path):
    model_hash = _monkeypatch_snapshot_source(monkeypatch, _rows(perfect_base=False))
    result = sf.train_verified_fusion(tmp_path, deploy=True)
    assert result["status"] == "DEPLOYED_RESTART_PREDICTOR"
    assert result["deployed"] is True
    assert result["brier_improvement"] > 0
    assert result["logloss_improvement"] > 0
    model = sf.load_active_fusion(tmp_path, model_hash)
    assert model is not None
    assert model.fit_markets >= 250
    assert model.evaluation_markets == sf.EVAL_MARKETS


def test_refuses_activation_when_original_model_already_beats_fusion(monkeypatch, tmp_path):
    model_hash = _monkeypatch_snapshot_source(monkeypatch, _rows(perfect_base=True))
    result = sf.train_verified_fusion(tmp_path, deploy=True)
    assert result["deployed"] is False
    assert result["status"] in {"HOLDOUT_NOT_BEATEN", "UNRELIABLE_BASE_MODEL_COEFFICIENT"}
    assert sf.load_active_fusion(tmp_path, model_hash) is None


def test_anchored_correction_preserves_base_log_odds_and_learns_incremental_signal():
    import math
    import numpy as np
    from sklearn.preprocessing import StandardScaler

    # Each log-odds level occurs with both signs of a second signal.
    vectors = np.array([[base, sign] for _ in range(80)
                        for base in (-1., 1.) for sign in (-1., 1.)])
    labels = (vectors[:, 1] > 0).astype(int)
    scaler = StandardScaler().fit(vectors)
    weights, intercept = sf._anchored_fit(vectors, labels, scaler)
    logits = scaler.transform(vectors) @ weights + intercept
    assert logits[2] - logits[0] == pytest.approx(2.0)
    assert logits[1] > logits[0]
    assert math.isfinite(intercept)


def test_evaluate_chooses_before_validation_and_writes_nothing(monkeypatch, tmp_path):
    from dataclasses import replace

    rows = _rows(perfect_base=False)
    _monkeypatch_snapshot_source(monkeypatch, rows)
    first = sf.train_verified_fusion(tmp_path)
    for i in range(len(rows) - sf.EVAL_MARKETS, len(rows)):
        rows[i] = replace(rows[i], actual_yes=1 - rows[i].actual_yes)
    second = sf.train_verified_fusion(tmp_path)
    assert first["selected_method"] == second["selected_method"]
    assert first["calibration_log_loss"] == second["calibration_log_loss"]
    assert first["fused_accuracy"] == 1 and second["fused_accuracy"] == 0
    assert second["status"] == "HOLDOUT_NOT_BEATEN"
    assert list(tmp_path.iterdir()) == []


def test_evaluate_cli_runs_read_only(monkeypatch, tmp_path):
    _monkeypatch_snapshot_source(monkeypatch, _rows(perfect_base=False))
    assert sf.main(["evaluate", "--root", str(tmp_path)]) == 0
    assert list(tmp_path.iterdir()) == []


def test_active_comparison_uses_previously_issued_probabilities(monkeypatch, tmp_path):
    from dataclasses import replace

    rows = _rows(perfect_base=False)
    model_hash = _monkeypatch_snapshot_source(monkeypatch, rows)
    sf.train_verified_fusion(tmp_path, deploy=True)
    active = sf.load_active_fusion(tmp_path, model_hash)
    assert sf.train_verified_fusion(tmp_path)["status"] == "INSUFFICIENT_ACTIVE_FUSION_EVIDENCE"
    for i in range(len(rows) - sf.EVAL_MARKETS, len(rows)):
        rows[i] = replace(rows[i], applied_fusion_hash=active.sha256,
                          issued_p_yes=1.0 - rows[i].actual_yes)
    result = sf.train_verified_fusion(tmp_path)
    assert result["base_accuracy"] == 0
    assert result["comparison_fusion_hash"] == active.sha256
    assert active.training_through_ts_ns == max(r.fetched_ts_ns for r in rows)
    assert result["deployed"] is False
    assert sf.load_active_fusion(tmp_path, model_hash) == active
