"""Synthetic fixtures exercise the decision harness independently of market skill."""
from dataclasses import replace
import json
import math
from types import SimpleNamespace

import pytest

from kalshi_edge.bootstrap import confidence_harness_480 as harness
from kalshi_edge.bootstrap.signal_fusion_480 import _Example

MODEL = "a" * 64
NS = 10**9


def rows(n):
    examples = []
    for i in range(n):
        ts = (1_800_000_000 + i * 900) * NS
        p = .76 if i % 2 else .24
        y = int(p > .5) if i % 5 else int(p < .5)
        examples.append(_Example(str(i), ts, ts + 600 * NS, p, 1., (), y,
                                 issued_p_yes=p))
    return examples


def test_adjustment_preserves_direction_and_equal_confidence_has_equal_adjustment():
    for p in (0., .01, .31, math.nextafter(.5, 0), .5, .69, .99, 1.):
        for slope in (.5, 1., 2.):
            q = harness.adjust(p, slope)
            assert 0 <= q <= 1 and (q >= .5) == (p >= .5)
            assert q == pytest.approx(1 - harness.adjust(1 - p, slope))
    assert harness.adjust(.69, 1.) == .69


def test_overlap_explains_each_issued_call_and_honors_risk_veto():
    examples = rows(4)
    examples = [replace(r, issued_p_yes=p, actual_yes=y, risk_z=z)
                for r, p, y, z in zip(examples, [.7,.68,.8,.9], [1,0,0,1], [1,1,1,.2])]
    result = harness.compare(examples, [.68,.7,.8,.99])
    assert result["overlap"] == {
        "both": {"markets":1,"correct":0}, "incumbent_only":{"markets":1,"correct":1},
        "harness_only":{"markets":1,"correct":0}, "neither":{"markets":1,"correct":None}}
    assert result["incumbent"]["qualified"] == result["harness"]["qualified"] == 2


def test_freeze_excludes_inspected_tail_late_labels_and_scores_only_after_sealing(tmp_path, monkeypatch):
    examples = rows(850)
    historical = rows(650)
    cutoff = historical[-1].fetched_ts_ns
    # A delayed historical settlement was unavailable at the start of development validation.
    historical[5] = replace(historical[5], fetched_ts_ns=cutoff + 1)
    examples[:650] = historical
    def finals(root):
        return [SimpleNamespace(
            prediction_ts_ns=r.checkpoint_ts_ns, scheduled_ts_ns=r.checkpoint_ts_ns,
            market_ticker=r.ticker, model_hash=MODEL, fusion_hash=None, checkpoint_seconds=480,
            coin_flip_policy=harness.COIN_FLIP_POLICY, coin_flip_risk_z=r.risk_z,
            p_yes=r.issued_p_yes, p_no=1-r.issued_p_yes, reason=None,
            forecast=harness.decision(r.issued_p_yes, r.risk_z)) for r in examples]

    missing = set()
    def settlement(root, f):
        assert f.market_ticker not in reserved
        r = examples[int(f.market_ticker)]
        return None if f.market_ticker in missing else SimpleNamespace(
            fetched_ts_ns=r.fetched_ts_ns, result="yes" if r.actual_yes else "no")

    reserved = {"702"}
    monkeypatch.setattr(harness, "_forecasts", finals)
    monkeypatch.setattr(harness, "_load_saved_settlement", settlement)
    close = examples[702].checkpoint_ts_ns + 480 * NS
    monkeypatch.setattr(harness, "load_windows", lambda root: [{"first_close_ns":close, "last_close_ns":close}])
    sealed = examples[680].checkpoint_ts_ns
    monkeypatch.setattr(harness, "load_default_bundle", lambda root: SimpleNamespace(bundle_sha256=MODEL))
    monkeypatch.setattr(harness, "load_active_fusion", lambda *args: None)
    monkeypatch.setattr(harness, "_verified_examples", lambda *args: (examples, {}))
    monkeypatch.setattr(harness.time, "time_ns", lambda: sealed)
    artifact = tmp_path/"research"/"frozen.json"
    root = tmp_path/"bootstrap"
    report = harness.freeze(root, artifact, cutoff)
    assert report["development"]["fusion_tail_excluded"] == 100
    assert report["development"]["max_fit_receipt_ns"] < historical[550].checkpoint_ts_ns
    assert report["development"]["last_validation_checkpoint_ns"] < historical[550].checkpoint_ts_ns
    assert report["development"]["max_fit_receipt_ns"] < report["development"]["first_validation_checkpoint_ns"]
    saved = artifact.read_bytes()
    assert harness.freeze(root, artifact, cutoff)["sha256"] == report["sha256"]
    monkeypatch.setattr(harness.time, "time_ns", lambda: examples[-1].fetched_ts_ns)
    result = harness.score(root, artifact)
    assert result["status"] == "FORWARD_COMPLETE" and result["markets"] == 100
    assert result["first_checkpoint_ns"] > sealed
    missing.add("681")
    pending = harness.score(root, artifact)
    assert pending["settled"] == 99 and pending["eligible"] == 100 and "overlap" not in pending
    assert saved == artifact.read_bytes()
    examples[:] = examples[:700]
    assert "harness" not in harness.score(root, artifact)
    damaged = json.loads(saved)
    damaged["slopes"]["above"] += .01
    artifact.write_text(json.dumps(damaged))
    with pytest.raises(ValueError, match="integrity"):
        harness.score(root, artifact)

def test_opposite_side_reliability_can_exchange_gate_members_with_fixed_direction():
    examples = rows(600)
    # UP is underconfident, DOWN is overconfident in this constructed sample.
    examples = [replace(r, actual_yes=(1 if r.issued_p_yes > .5 else int(i % 4 == 0)))
                for i, r in enumerate(examples)]
    slopes = harness._calibration(examples)
    assert slopes["above"] > slopes["pooled"] > slopes["below"]
    assert harness.adjust(.68, slopes["above"]) > .69
    assert harness.adjust(.30, slopes["below"]) > .31


def test_walkforward_uses_only_earlier_available_labels_and_disjoint_blocks(monkeypatch):
    examples = rows(520)
    examples[0] = replace(examples[0], fetched_ts_ns=examples[400].checkpoint_ts_ns)
    fits = []

    def fit(training):
        fits.append(training)
        return dict(above=1., below=1.)

    monkeypatch.setattr(harness, "_calibration", fit)
    result = harness._walk_folds(examples)
    assert [f["markets"] for f in result["folds"]] == [100] * 3
    assert result["markets"] == 300
    assert result["pooled"]["incumbent"] == result["pooled"]["harness"]
    assert result["matched_count_incumbent"]["correct"] == result["pooled"]["harness"]["correct"]
    for fold, training in zip(result["folds"], fits):
        assert max(r.fetched_ts_ns for r in training) < fold["first_checkpoint_ns"]
    assert result["folds"][0]["last_checkpoint_ns"] < result["folds"][1]["first_checkpoint_ns"]


def test_matched_coverage_ranking_honors_veto_and_uses_original_confidence():
    examples = [replace(r, issued_p_yes=p, actual_yes=y, risk_z=z)
                for r, p, y, z in zip(rows(4), [.99, .85, .15, .55], [1,1,1,0], [.1,1,1,1])]
    assert harness._matched_correct(examples, 2) == 1
    assert harness._matched_correct(examples, 0) == 0
