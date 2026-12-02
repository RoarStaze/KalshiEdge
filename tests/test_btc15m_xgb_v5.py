import time

import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v5 import (
    fit_frozen, FrozenXGB, save_frozen, load_frozen, decision,
    capture, report, FILENAME,
)
from kalshi_edge.bootstrap.final_forecast import FinalForecastRecord, FinalForecastWriter
from kalshi_edge.bootstrap.final_history import OfficialSettlement, _save_settlement
from kalshi_edge.bootstrap.forward_feature_evidence_480 import (
    build_forward_snapshot, Forward480FeatureWriter,
)
from kalshi_edge.bootstrap.types import FeatureRow

NS = 1_000_000_000


@pytest.fixture
def frozen(tmp_path):
    rng = np.random.default_rng(9)
    x = rng.normal(size=(800, 2))
    y = (x[:, 0] > 0).astype(int)
    artifact = fit_frozen(x, y, ["btc_distance", "kalshi_mid"],
                          dataset_sha256="a"*64, trained_through_ns=time.time_ns()-1800*NS,
                          rounds=12, threads=1)
    save_frozen(tmp_path/FILENAME, artifact)
    return load_frozen(tmp_path/FILENAME)


def test_artifact_integrity_and_exclusive_write(tmp_path, frozen):
    import json
    path = tmp_path/FILENAME
    with pytest.raises(FileExistsError):
        save_frozen(path, frozen.metadata)
    raw = json.loads(path.read_text())
    raw["threshold"] = .69 if raw["threshold"] != .69 else .95
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError):
        load_frozen(path)


def test_exact_schema_and_no_past_scoring(frozen):
    ts = frozen.metadata["frozen_at_ns"]+NS
    assert 0 <= frozen.score({"btc_distance":1., "kalshi_mid":.6},ts) <= 1
    with pytest.raises(ValueError):
        frozen.score({"btc_distance":1.},ts)
    with pytest.raises(ValueError):
        frozen.score({"btc_distance":1., "kalshi_mid":.6},ts-NS)


def test_gate_no_threshold_means_skip():
    assert decision(.99, None) == "SKIP"
    assert decision(.90, .90) == "ABOVE"
    assert decision(.05, .90) == "BELOW"


def test_capture_and_official_settlement_join(tmp_path, frozen):
    ts = frozen.metadata["frozen_at_ns"]+NS
    final = FinalForecastRecord(market_ticker="KXBTC15M-TEST", strike=100000.,
        scheduled_ts_ns=ts, prediction_ts_ns=ts, seconds_remaining=480.,
        checkpoint_seconds=480, forecast="ABOVE", p_yes=.8, p_no=.2,
        model_hash="b"*64, kalshi_yes_bid=.7, kalshi_yes_ask=.8)
    path = FinalForecastWriter(tmp_path).save(final,market_close_ts_ns=ts+480*NS)
    row = FeatureRow(market_ticker=final.market_ticker, market_date="2026-01-01",
        split_group_id=final.market_ticker, checkpoint_ts_ns=ts, label_yes=0,
        features={"btc_distance":1., "kalshi_mid":.6},
        source_max_ts_ns={"binance":ts,"kalshi":ts})
    snap = build_forward_snapshot(final,path,row)
    Forward480FeatureWriter(tmp_path).save(snap)
    saved = capture(tmp_path,frozen,final,now_ns=lambda:ts+2*NS)
    assert saved is not None
    assert report(tmp_path,frozen)["counts"]["pending"] == 1
    close=ts+480*NS
    settlement = OfficialSettlement(market_ticker=final.market_ticker,market_close_ts_ns=close,
        result="yes",actual_side="ABOVE",fetched_ts_ns=close+60*NS,market_status="settled")
    _save_settlement(tmp_path,final,settlement)
    result=report(tmp_path,frozen)
    assert result["counts"]["paired_settled"] == 1
    assert result["incumbent_policy"]["correct"] == 1
    assert result["promotion_allowed"] is False


def test_capture_refuses_late_or_old_forecasts(tmp_path, frozen):
    ts = frozen.metadata["frozen_at_ns"]+NS
    final = FinalForecastRecord(market_ticker="KXBTC15M-LATE",strike=100000.,
        scheduled_ts_ns=ts,prediction_ts_ns=ts,seconds_remaining=480.,
        checkpoint_seconds=480,forecast="SKIP")
    assert capture(tmp_path,frozen,final,now_ns=lambda:ts+30*NS) is None
