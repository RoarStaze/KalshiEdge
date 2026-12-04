from pathlib import Path

import pytest

from kalshi_edge.bootstrap.protected_holdout import (
    ROUND_NS, HOLDOUT_SIZE, reserve, load_windows, is_reserved,
)
from kalshi_edge.bootstrap.current_history import decision, summarize


def test_reserve_is_idempotent_and_prospective(tmp_path):
    now = 100 * ROUND_NS + 1
    window = reserve(tmp_path, now_ns=now)
    assert window["first_close_ns"] > now + 480 * 10**9
    assert window["last_close_ns"] - window["first_close_ns"] == (HOLDOUT_SIZE - 1) * ROUND_NS
    assert reserve(tmp_path, now_ns=now + ROUND_NS) == window
    assert is_reserved(load_windows(tmp_path), window["first_close_ns"])
    assert is_reserved(load_windows(tmp_path), window["last_close_ns"])
    assert not is_reserved(load_windows(tmp_path), window["last_close_ns"] + ROUND_NS)


def test_retired_windows_remain_protected(tmp_path):
    first = reserve(tmp_path, now_ns=100 * ROUND_NS)
    with pytest.raises(ValueError):
        reserve(tmp_path, now_ns=first["last_close_ns"], rotate=True)
    second = reserve(tmp_path, now_ns=first["last_close_ns"] + ROUND_NS, rotate=True)
    windows = load_windows(tmp_path)
    assert len(windows) == 2
    assert is_reserved(windows, first["first_close_ns"])
    assert is_reserved(windows, second["first_close_ns"])


def test_strict_probability_gate_and_risk_veto():
    assert decision(.69, 1.) == "SKIP"
    assert decision(.8, .2) == "SKIP"
    assert decision(.8, .21) == "ABOVE"
    assert decision(.1, .3) == "BELOW"


def test_unavailable_and_pending_do_not_inflate_accuracy():
    rows = [
        dict(forecast="ABOVE", actual_side="ABOVE", verdict="CORRECT"),
        dict(forecast="BELOW", actual_side="ABOVE", verdict="INCORRECT"),
        dict(forecast="SKIP", actual_side="ABOVE", verdict="SKIP"),
        dict(forecast="UNAVAILABLE", actual_side="ABOVE", verdict="UNAVAILABLE"),
        dict(forecast="ABOVE", actual_side=None, verdict="PENDING"),
    ]
    s = summarize(rows)
    assert s["accuracy"] == .5
    assert s["settled_directional_forecasts"] == 2
    assert s["unavailable"] == 1
    assert s["pending_settlement"] == 1
    assert s["settled_decision_coverage"] == .5
