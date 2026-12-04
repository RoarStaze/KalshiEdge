from __future__ import annotations

import base64
import hashlib
import json
import pickle
from pathlib import Path
from types import SimpleNamespace

import pytest

from kalshi_edge.bootstrap import artifact, evaluate, training
from kalshi_edge.bootstrap.binance_history import BinanceBar
from kalshi_edge.bootstrap.config import BootstrapSettings
from kalshi_edge.bootstrap.live_kalshi import BRTIObservation, LiveMarket, LiveQuote, LiveTrade
from kalshi_edge.bootstrap.models import ResidualModel, Stacker
from kalshi_edge.bootstrap.types import FeedQuality


NS = 1_000_000_000
BASE = 1_800_000_000_000_000_000
OPEN = BASE
CLOSE = OPEN + 900 * NS


class DummyClassifier:
    def __init__(self, probability: float) -> None:
        self.probability = probability

    def predict_proba(self, matrix):
        import numpy as np

        return np.asarray([[1.0 - self.probability, self.probability] for _ in matrix], dtype=float)


class DummyCalibrator:
    method = "identity"

    def predict(self, values):
        return list(values)


class DummyStructural:
    def __init__(self, normal: float = 0.64, final: float = 0.81) -> None:
        self.normal = normal
        self.final = final
        self.last_final_state = None

    def predict_proba(self, _state):
        return self.normal

    def predict_final_minute(self, state):
        self.last_final_state = state
        return self.final


class DummyPipeline:
    def __init__(self, required=("seconds_remaining", "strike", "btc_close", "btc_realized_vol_60s", "btc_return_5s", "btc_return_5s_available", "kalshi_mid", "kalshi_quote_available")) -> None:
        self.outcome_feature_names = ("btc_close",)
        self.required_feature_names = tuple(required)
        self.outcome_model_name = "dummy"
        self.outcome_model = DummyClassifier(0.67)
        self.logistic_model = DummyClassifier(0.61)
        self.structural_model = DummyStructural()
        self.residual_model = ResidualModel(
            intercept=0.0,
            coefficients=(0.0,),
            feature_means=(0.0,),
            feature_scales=(1.0,),
            component_weight=0.0,
        )
        self.stacker = Stacker({"kalshi_prior": 0.25, "historical_ml": 0.5, "structural": 0.25, "residual_corrected": 0.0})
        self.calibrator = DummyCalibrator()

    def predict(self, rows):
        # The direct pre-final-minute path is intentionally deterministic for tests.
        return {
            "candidate": [0.66 for _ in rows],
            "kalshi_prior": [0.60 for _ in rows],
            "structural": [0.64 for _ in rows],
            "logistic": [0.61 for _ in rows],
            "naive_50": [0.5 for _ in rows],
            "historical_ml": [0.67 for _ in rows],
            "residual_corrected": [0.60 for _ in rows],
        }


def _bundle(feature_names, *, stage="promoted", payload=b"pipeline") -> artifact.ModelBundle:
    digest = hashlib.sha256(payload).hexdigest()
    bundle = artifact.ModelBundle(
        stage=stage,
        model_version=training.MODEL_VERSION,
        git_sha="a" * 40,
        random_seed=73115,
        feature_schema_version=training.FEATURE_SCHEMA_VERSION,
        feature_names=tuple(feature_names),
        boundaries=artifact.SplitBoundaries(
            train_start_ts_ns=1,
            train_end_ts_ns=2,
            calibration_start_ts_ns=3,
            calibration_end_ts_ns=4,
            lockbox_start_ts_ns=5,
            lockbox_end_ts_ns=6,
        ),
        input_hashes={"derived/features.parquet": "b" * 64},
        training_config_hash="c" * 64,
        library_versions={"python": "3.13"},
        components=(),
        calibration_method="identity",
        leakage_audit=artifact.LeakageEvidence(passed=True, finding_count=0),
        metrics={},
        serialized_pipeline_b64=base64.b64encode(payload).decode("ascii"),
        serialized_pipeline_sha256=digest,
        source_experiment_sha256="d" * 64 if stage == "promoted" else None,
        promotion_rule=evaluate.PROMOTION_RULE_ID if stage == "promoted" else None,
    )
    return bundle.model_copy(update={"bundle_sha256": artifact.bundle_sha256(bundle)})


def _healthy_state(now_ns: int, *, final_minute: bool = False):
    from kalshi_edge.bootstrap.live import LiveFeatureState

    state = LiveFeatureState()
    state.update_market(LiveMarket(ticker="KXBTC15M-TEST", strike=60_000.0, open_ts_ns=OPEN, close_ts_ns=CLOSE, open_interest=17.0))

    # One completed historical minute supplies candle-compatible quote features.
    state.update_kalshi(LiveQuote(market_ticker="KXBTC15M-TEST", source_ts_ns=now_ns - 61 * NS, yes_bid=0.58, yes_ask=0.62))
    state.update_kalshi(LiveTrade(market_ticker="KXBTC15M-TEST", source_ts_ns=now_ns - 61 * NS, yes_price=0.60, count=2.0, taker_side="yes"))
    # Current diagnostics/staleness are independent of the completed candle contract.
    state.update_kalshi(LiveQuote(market_ticker="KXBTC15M-TEST", source_ts_ns=now_ns - NS, yes_bid=0.59, yes_ask=0.61))
    state.update_kalshi(LiveTrade(market_ticker="KXBTC15M-TEST", source_ts_ns=now_ns - NS, yes_price=0.60, count=1.0, taker_side="no"))

    first_bar = max(OPEN, now_ns - 700 * NS)
    for ts_ns in range(first_bar, now_ns, NS):
        seconds = (ts_ns - OPEN) // NS
        price = 59_900.0 + 0.20 * seconds
        state.update_binance(
            BinanceBar(
                ts_ns=ts_ns,
                open=price - 0.05,
                high=price + 0.10,
                low=price - 0.10,
                close=price,
                base_volume=1.0,
                quote_volume=price,
                trade_count=2,
                taker_buy_base=0.55,
                taker_buy_quote=price * 0.55,
            )
        )

    if not final_minute:
        state.update_brti(BRTIObservation(source_ts_ns=now_ns - NS, value=60_001.0))
    return state


def _predictor(state, *, features=None, required=None, kalshi_stale=5.0, binance_stale=5.0):
    from kalshi_edge.bootstrap.live import LivePredictor

    pipeline = DummyPipeline(required=required or tuple(features or DummyPipeline().required_feature_names))
    bundle = _bundle(features or pipeline.required_feature_names)
    return LivePredictor(
        state=state,
        bundle=bundle,
        pipeline=pipeline,
        settings=BootstrapSettings(kalshi_stale_seconds=kalshi_stale, binance_stale_seconds=binance_stale),
    )


def test_live_feature_state_reuses_causal_historical_feature_semantics() -> None:
    now = CLOSE - 120 * NS
    state = _healthy_state(now)
    row = state.feature_row(now)

    assert row.checkpoint_ts_ns == now
    assert row.features["seconds_remaining"] == 120.0
    assert row.features["strike"] == 60_000.0
    assert row.features["kalshi_quote_available"] == 1.0
    assert row.features["kalshi_mid"] == 0.60
    assert row.features["btc_close"] > 0.0
    assert max(row.source_max_ts_ns.values()) <= now



def test_live_candle_boundary_matches_historical_conservative_cutoff() -> None:
    from kalshi_edge.bootstrap.live import LiveFeatureState

    now = CLOSE - 240 * NS
    state = LiveFeatureState()
    state.update_market(LiveMarket(
        ticker="KXBTC15M-TEST", strike=60_000.0,
        open_ts_ns=OPEN, close_ts_ns=CLOSE,
    ))
    state.update_kalshi(LiveQuote(
        market_ticker="KXBTC15M-TEST", source_ts_ns=now - 61 * NS,
        yes_bid=0.20, yes_ask=0.40,
    ))
    state.update_kalshi(LiveQuote(
        market_ticker="KXBTC15M-TEST", source_ts_ns=now - NS,
        yes_bid=0.80, yes_ask=0.90,
    ))
    state.update_binance(BinanceBar(
        ts_ns=now - 2 * NS,
        open=60_000.0, high=60_000.0,
        low=60_000.0, close=60_000.0,
        base_volume=1.0, quote_volume=60_000.0,
        trade_count=1, taker_buy_base=0.5,
        taker_buy_quote=30_000.0,
    ))

    exact = state.feature_row(now)
    assert exact.features["kalshi_mid"] == pytest.approx(0.30)
    assert exact.source_max_ts_ns["kalshi_candles"] == now - 60 * NS

    later = state.feature_row(now + 1)
    assert later.features["kalshi_mid"] == pytest.approx(0.85)
    assert later.source_max_ts_ns["kalshi_candles"] == now






def test_high_frequency_quotes_keep_last_completed_minute_candle() -> None:
    """Regression: 4,096 event cap dropped quote candles within seconds."""
    from kalshi_edge.bootstrap.live import LiveFeatureState

    now = CLOSE - 240 * NS
    previous_minute_end = now - 60 * NS
    state = LiveFeatureState()
    state.update_market(LiveMarket(
        ticker="KXBTC15M-TEST", strike=60_000.0,
        open_ts_ns=OPEN, close_ts_ns=CLOSE,
    ))
    state.update_kalshi(LiveQuote(
        market_ticker="KXBTC15M-TEST",
        source_ts_ns=previous_minute_end - NS,
        yes_bid=0.41, yes_ask=0.43,
    ))
    # Six thousand orderbook updates within just six seconds of a *later*
    # minute must not evict the immediately preceding completed minute.
    for i in range(6000):
        state.update_kalshi(LiveQuote(
            market_ticker="KXBTC15M-TEST",
            source_ts_ns=now - 40 * NS + i * 1_000_000,
            yes_bid=0.79, yes_ask=0.81,
        ))
    state.update_binance(BinanceBar(
        ts_ns=now - 2 * NS,
        open=60_000.0, high=60_000.0,
        low=60_000.0, close=60_000.0,
        base_volume=1.0, quote_volume=60_000.0,
        trade_count=1, taker_buy_base=0.5,
        taker_buy_quote=30_000.0,
    ))
    candles = state._completed_candles(now)
    previous = next(c for c in candles if c.end_ts_ns == previous_minute_end)
    assert previous.yes_bid_close == 0.41
    assert previous.yes_ask_close == 0.43
    assert len(state.quotes) == 1
    assert len(state._minute_quote_closes) == 2
    row = state.feature_row(now)
    assert row.features["kalshi_quote_available"] == 1.0
    assert row.features["kalshi_mid"] == pytest.approx(0.42)
    assert row.source_max_ts_ns["kalshi_candles"] == previous_minute_end


def test_burst_trades_preserve_300_second_flow_and_completed_minute_summary() -> None:
    """Regression: old 8,192-event limit truncated recent trade-flow windows."""
    from kalshi_edge.bootstrap.live import LiveFeatureState

    now = CLOSE - 120 * NS
    state = LiveFeatureState()
    ticker = "KXBTC15M-TEST"
    state.update_market(LiveMarket(
        ticker=ticker, strike=60_000.0,
        open_ts_ns=OPEN, close_ts_ns=CLOSE,
    ))
    early = now - 240 * NS
    state.update_kalshi(LiveTrade(
        market_ticker=ticker, source_ts_ns=early,
        yes_price=0.55, count=2.0, taker_side="yes",
    ))
    state.update_kalshi(LiveQuote(
        market_ticker=ticker, source_ts_ns=early,
        yes_bid=0.54, yes_ask=0.56,
    ))
    # A large, rapid burst of later trades should NOT erase the earlier
    # trade that is still inside the required 300-second causal window.
    for i in range(8500):
        state.update_kalshi(LiveTrade(
            market_ticker=ticker,
            source_ts_ns=now - 15 * NS + i * 1_000_000,
            yes_price=0.66 if i % 2 == 0 else 0.67,
            count=1.0, taker_side="no",
        ))
    state.update_binance(BinanceBar(
        ts_ns=now - 2 * NS,
        open=60_000.0, high=60_000.0,
        low=60_000.0, close=60_000.0,
        base_volume=1.0, quote_volume=60_000.0,
        trade_count=1, taker_buy_base=0.5,
        taker_buy_quote=30_000.0,
    ))
    row = state.feature_row(now)
    assert len(state.trades) == 8501
    assert row.features["kalshi_trade_volume_300s"] == pytest.approx(8502.0)
    old_minute_end = (early // (60 * NS) + 1) * 60 * NS
    historical = next(
        c for c in state._completed_candles(now)
        if c.end_ts_ns == old_minute_end
    )
    assert historical.volume == pytest.approx(2.0)
    assert historical.price_close == pytest.approx(0.55)
    assert historical.price_high == pytest.approx(0.55)


def test_minute_trade_aggregate_preserves_close_extremes_volume_and_boundary() -> None:
    from kalshi_edge.bootstrap.live import LiveFeatureState

    end = CLOSE - 240 * NS
    state = LiveFeatureState()
    ticker = "KXBTC15M-TEST"
    state.update_market(LiveMarket(
        ticker=ticker, strike=60_000.0,
        open_ts_ns=OPEN, close_ts_ns=CLOSE,
    ))
    for i, (price, count) in enumerate(
        ((0.4, 1.25), (0.6, 2.0), (0.3, 1.0), (0.5, 3.0))
    ):
        state.update_kalshi(LiveTrade(
            market_ticker=ticker,
            source_ts_ns=end - (4 - i) * NS,
            yes_price=price,
            count=count,
            taker_side="yes",
        ))

    # Equality to minute close is not enough to imply the closed candle is
    # already published. Preserve historical strict end < checkpoint rule.
    assert not state._completed_candles(end)
    candles = state._completed_candles(end + 1)
    assert len(candles) == 1
    candle = candles[0]
    assert candle.end_ts_ns == end
    assert candle.price_close == pytest.approx(0.5)
    assert candle.price_high == pytest.approx(0.6)
    assert candle.price_low == pytest.approx(0.3)
    assert candle.volume == pytest.approx(7.25)



def test_same_market_reconnect_discards_old_feed_state_and_recovers_timestamp_error() -> None:
    from kalshi_edge.bootstrap.live import LiveFeatureState

    state = LiveFeatureState()
    market = LiveMarket(
        ticker="KXBTC15M-TEST", strike=60000.0,
        open_ts_ns=OPEN, close_ts_ns=CLOSE,
    )
    state.update_market(market)
    state.update_kalshi(LiveQuote(
        market_ticker=market.ticker,
        source_ts_ns=OPEN + 60 * NS,
        yes_bid=0.50, yes_ask=0.51,
    ))
    state.update_kalshi(LiveTrade(
        market_ticker=market.ticker,
        source_ts_ns=OPEN + 60 * NS,
        yes_price=0.50, count=1.0, taker_side="yes",
    ))
    state.update_brti(BRTIObservation(
        source_ts_ns=OPEN + 60 * NS, value=60001.0,
    ))
    state.update_kalshi(LiveQuote(
        market_ticker=market.ticker,
        source_ts_ns=OPEN + 59 * NS,
        yes_bid=0.49, yes_ask=0.50,
    ))
    assert state.invalid_reason == "OUT_OF_ORDER_KALSHI_BOOK"

    # run_forever dispatches LiveMarket again for a fresh connection,
    # even when the tracked market ticker has not changed.
    state.update_market(market)
    assert state.invalid_reason is None
    assert state.latest_quote is None
    assert state.latest_brti is None
    assert not state.trades

    state.update_kalshi(LiveQuote(
        market_ticker=market.ticker,
        source_ts_ns=OPEN + 62 * NS,
        yes_bid=0.50, yes_ask=0.52,
    ))
    assert state.invalid_reason is None
    assert state.latest_quote.yes_bid == 0.50



def test_transient_crossed_quote_blocks_then_recovers_live_predictions() -> None:
    from kalshi_edge.bootstrap.live import LiveFeatureState

    state = LiveFeatureState()
    state.update_market(LiveMarket(
        ticker="KXBTC15M-TEST", strike=60000.0,
        open_ts_ns=OPEN, close_ts_ns=CLOSE,
    ))

    state.update_kalshi(LiveQuote(
        market_ticker="KXBTC15M-TEST",
        source_ts_ns=OPEN + 60 * NS,
        yes_bid=0.55, yes_ask=0.56,
    ))
    assert state.invalid_reason is None
    assert state.latest_quote.yes_bid == 0.55

    state.update_kalshi(LiveQuote(
        market_ticker="KXBTC15M-TEST",
        source_ts_ns=OPEN + 61 * NS,
        yes_bid=0.58, yes_ask=0.57,
    ))
    assert state.invalid_reason == "INCONSISTENT_KALSHI_QUOTE"
    assert state.latest_quote.yes_bid == 0.55

    state.update_kalshi(LiveQuote(
        market_ticker="KXBTC15M-TEST",
        source_ts_ns=OPEN + 62 * NS,
        yes_bid=0.56, yes_ask=0.57,
    ))
    assert state.invalid_reason is None
    assert state.latest_quote.yes_bid == 0.56

    # Recovery from a crossed book must not erase unrelated integrity faults.
    state.invalid_reason = "OUT_OF_ORDER_KALSHI_TRADE"
    state.update_kalshi(LiveQuote(
        market_ticker="KXBTC15M-TEST",
        source_ts_ns=OPEN + 63 * NS,
        yes_bid=0.54, yes_ask=0.55,
    ))
    assert state.invalid_reason == "OUT_OF_ORDER_KALSHI_TRADE"



def test_predictor_constructor_rejects_unpromoted_unsealed_or_hash_mismatched_bundle() -> None:
    from kalshi_edge.bootstrap.live import LiveModelError, LivePredictor

    state = _healthy_state(CLOSE - 120 * NS)
    pipeline = DummyPipeline()
    settings = BootstrapSettings()
    promoted = _bundle(pipeline.required_feature_names)

    with pytest.raises(LiveModelError):
        LivePredictor(
            state=state,
            bundle=_bundle(pipeline.required_feature_names, stage="experiment"),
            pipeline=pipeline,
            settings=settings,
        )

    with pytest.raises(LiveModelError):
        LivePredictor(
            state=state,
            bundle=promoted.model_copy(update={"bundle_sha256": None}),
            pipeline=pipeline,
            settings=settings,
        )

    with pytest.raises(LiveModelError):
        LivePredictor(
            state=state,
            bundle=promoted.model_copy(update={"bundle_sha256": "0" * 64}),
            pipeline=pipeline,
            settings=settings,
        )


def test_predictor_fails_closed_for_required_live_health_and_schema_errors() -> None:
    from kalshi_edge.bootstrap.live import LiveFeatureState

    now = CLOSE - 120 * NS

    missing_market = LiveFeatureState()
    result = _predictor(missing_market).predict(now)
    assert result.status == "NO_PREDICTION" and result.reason == "MISSING_ACTIVE_MARKET"

    missing_brti = _healthy_state(now)
    missing_brti.brti_observations.clear()
    result = _predictor(missing_brti).predict(now)
    assert result.status == "NO_PREDICTION" and result.reason == "MISSING_BRTI"

    stale_quote = _healthy_state(now)
    stale_quote.latest_quote_ts_ns = now - 10 * NS
    result = _predictor(stale_quote).predict(now)
    assert result.status == "NO_PREDICTION" and result.reason == "STALE_KALSHI_BOOK"

    stale_binance = _healthy_state(now)
    stale_binance.latest_binance_ts_ns = now - 10 * NS
    result = _predictor(stale_binance).predict(now)
    assert result.status == "NO_PREDICTION" and result.reason == "STALE_BINANCE"

    schema = _healthy_state(now)
    result = _predictor(schema, features=(*DummyPipeline().required_feature_names, "trained_only_missing")).predict(now)
    assert result.status == "NO_PREDICTION" and result.reason == "FEATURE_SCHEMA_MISMATCH"

    model_mismatch = _healthy_state(now)
    predictor = _predictor(model_mismatch, features=DummyPipeline().required_feature_names, required=("btc_close",))
    result = predictor.predict(now)
    assert result.status == "NO_PREDICTION" and result.reason == "PROMOTED_MODEL_FEATURE_MISMATCH"


def test_predictor_rejects_inconsistent_market_quote_and_outside_market_window() -> None:
    now = CLOSE - 120 * NS
    state = _healthy_state(now)
    state.update_kalshi(LiveQuote(market_ticker="KXBTC15M-TEST", source_ts_ns=now, yes_bid=0.70, yes_ask=0.60))
    result = _predictor(state).predict(now)
    assert result.status == "NO_PREDICTION" and result.reason == "INCONSISTENT_KALSHI_QUOTE"

    state = _healthy_state(now)
    result = _predictor(state).predict(CLOSE + NS)
    assert result.status == "NO_PREDICTION" and result.reason == "NO_ACTIVE_MARKET_AT_TIMESTAMP"


def test_pre_final_minute_prediction_contains_full_diagnostics() -> None:
    now = CLOSE - 120 * NS
    state = _healthy_state(now)
    result = _predictor(state).predict(now)

    assert result.status == "OK"
    assert result.p_yes == pytest.approx(0.66)
    assert result.p_no == pytest.approx(0.34)
    assert result.predicted_side == "ABOVE"
    assert result.strike == 60_000.0
    assert result.seconds_remaining == 120.0
    assert result.kalshi_yes_bid == 0.59
    assert result.kalshi_yes_ask == 0.61
    assert result.kalshi_prior is not None
    assert result.brti_value == 60_001.0
    assert result.btc_reference is not None
    assert result.structural_probability == 0.64
    assert result.ml_probability == 0.67
    assert result.residual_probability == 0.60
    assert result.final_probability == pytest.approx(0.66)
    assert 0.0 <= result.confidence <= 1.0
    assert result.component_disagreement is not None
    assert result.model_hash is not None
    assert result.model_version == "bootstrap-hybrid-v5"
    assert result.feed_quality.healthy is True


def test_final_minute_uses_only_unique_contiguous_official_brti_observations() -> None:
    now = CLOSE - 30 * NS
    final_start = CLOSE - 60 * NS
    state = _healthy_state(now, final_minute=True)
    for second in range(30):
        state.update_brti(
            BRTIObservation(
                source_ts_ns=final_start + second * NS + 100_000_000,
                value=60_000.0 + second,
            )
        )

    predictor = _predictor(state)
    result = predictor.predict(now)
    assert result.status == "OK"
    assert result.structural_probability == pytest.approx(0.81)
    final_state = predictor.pipeline.structural_model.last_final_state
    assert final_state is not None
    assert final_state.elapsed_observations == 30
    assert [item.second_index for item in final_state.observations] == list(range(30))
    assert final_state.observations[-1].value == 60_029.0

    missing = _healthy_state(now, final_minute=True)
    for second in range(30):
        if second == 5:
            continue
        missing.update_brti(BRTIObservation(source_ts_ns=final_start + second * NS + 100_000_000, value=60_000.0))
    failed = _predictor(missing).predict(now)
    assert failed.status == "NO_PREDICTION"
    assert failed.reason == "INCOMPLETE_FINAL_MINUTE_BRTI"

    duplicate = _healthy_state(now, final_minute=True)
    for second in range(30):
        duplicate.update_brti(BRTIObservation(source_ts_ns=final_start + second * NS + 100_000_000, value=60_000.0))
    duplicate.update_brti(BRTIObservation(source_ts_ns=final_start + 29 * NS + 200_000_000, value=60_001.0))
    failed = _predictor(duplicate).predict(now)
    assert failed.status == "NO_PREDICTION"
    assert failed.reason == "AMBIGUOUS_FINAL_MINUTE_BRTI"


def test_default_loader_accepts_only_hash_verified_promoted_bundle(tmp_path: Path) -> None:
    from kalshi_edge.bootstrap.live import LiveModelError, load_default_bundle

    root = tmp_path / "bootstrap"
    promoted = _bundle(("btc_close",), stage="promoted")
    promoted_path = artifact.save_model_bundle(promoted, root / "models" / "promoted")
    sealed = artifact.load_model_bundle(promoted_path)
    default = root / "models" / "default.json"
    default.parent.mkdir(parents=True, exist_ok=True)
    default.write_text(
        json.dumps({"bundle_sha256": sealed.bundle_sha256, "path": promoted_path.relative_to(root).as_posix()}),
        encoding="utf-8",
    )
    loaded = load_default_bundle(root)
    assert loaded.bundle_sha256 == sealed.bundle_sha256
    assert loaded.stage == "promoted"

    legacy = _bundle(("btc_close",), stage="promoted").model_copy(
        update={
            "model_version": "bootstrap-hybrid-v1",
            "feature_schema_version": 1,
            "promotion_rule": "kalshi-lockbox-v1:both-nonworse-one-improves-ece-bounded",
            "bundle_sha256": None,
        }
    )
    legacy = legacy.model_copy(update={"bundle_sha256": artifact.bundle_sha256(legacy)})
    legacy_path = artifact.save_model_bundle(legacy, root / "models" / "promoted")
    legacy_sealed = artifact.load_model_bundle(legacy_path)
    default.write_text(
        json.dumps({"bundle_sha256": legacy_sealed.bundle_sha256, "path": legacy_path.relative_to(root).as_posix()}),
        encoding="utf-8",
    )
    with pytest.raises(LiveModelError, match="obsolete"):
        load_default_bundle(root)

    experiment = _bundle(("btc_close",), stage="experiment")
    experiment_path = artifact.save_model_bundle(experiment, root / "models" / "experiments")
    default.write_text(
        json.dumps({"bundle_sha256": experiment_path.stem, "path": experiment_path.relative_to(root).as_posix()}),
        encoding="utf-8",
    )
    with pytest.raises(LiveModelError):
        load_default_bundle(root)

    default.write_text(json.dumps({"bundle_sha256": "0" * 64, "path": "../escape.json"}), encoding="utf-8")
    with pytest.raises(LiveModelError):
        load_default_bundle(root)


def test_prediction_jsonl_writer_is_bootstrap_only_and_canonical(tmp_path: Path) -> None:
    from kalshi_edge.bootstrap.live import PredictionJsonlWriter

    now = CLOSE - 120 * NS
    record = _predictor(_healthy_state(now)).predict(now)
    writer = PredictionJsonlWriter(tmp_path / "bootstrap")
    path = writer.append(record)

    assert "predictions" in path.parts
    assert path.name == "predictions.jsonl"
    payload = json.loads(path.read_text(encoding="utf-8").strip())
    assert payload["status"] == "OK"
    assert payload["model_version"] == "bootstrap-hybrid-v5"
    assert payload["final_probability"] == pytest.approx(0.66)

    with pytest.raises(ValueError):
        PredictionJsonlWriter(tmp_path / "data" / "raw")


def test_predict_live_cli_dispatches_only_to_task9_entrypoint(monkeypatch) -> None:
    from kalshi_edge.cli import main

    called = []

    def fake_run_live():
        called.append(True)
        return 0

    # This import is intentionally expected to fail in the RED cycle until live.py exists.
    import kalshi_edge.bootstrap.live as live

    monkeypatch.setattr(live, "run_live", fake_run_live)
    assert main(["predict-live"]) == 0
    assert called == [True]


def test_v6_brti_shadow_preserves_original_model_prediction():
    now = CLOSE - 240 * NS
    state = _healthy_state(now)
    result = _predictor(state).predict(now)

    assert result.status == "OK"
    assert result.final_probability == pytest.approx(0.66)

    assert result.brti_shadow_probability is not None
    assert 0.0 <= result.brti_shadow_probability <= 1.0

    assert result.brti_source_ts_ns == state.latest_brti_ts_ns
    assert result.binance_source_ts_ns == state.latest_binance_ts_ns

    expected_gap = (
        (state.latest_brti.value - state.latest_bar.close)
        / state.market.strike * 10_000
    )
    assert result.brti_binance_gap_bps == pytest.approx(expected_gap)


def test_v6_shadow_fields_are_backward_compatible():
    from kalshi_edge.bootstrap.live import LivePredictionRecord

    now = CLOSE - 240 * NS
    result = _predictor(_healthy_state(now)).predict(now)
    data = result.model_dump(mode="json")

    new_fields = (
        "brti_source_ts_ns",
        "binance_source_ts_ns",
        "brti_binance_gap_bps",
        "brti_shadow_probability",
        "brti_shadow_expected_move_pct",
    )

    for field in new_fields:
        data.pop(field, None)

    restored = LivePredictionRecord.model_validate(data)

    for field in new_fields:
        assert getattr(restored, field) is None


def test_live_checkpoint_durable_lock_precedes_continuous_prediction_io():
    """A slow or failed 1 Hz diagnostics write must not eat the final lock."""
    from kalshi_edge.bootstrap.live import persist_prediction_tick

    events = []
    market = SimpleNamespace(ticker="KXBTC15M-TEST", close_ts_ns=CLOSE)
    prediction = SimpleNamespace(prediction_ts_ns=CLOSE - 240 * NS)
    final = SimpleNamespace(market_ticker=market.ticker)

    class Gate:
        def evaluate(self, market_arg, *, now_ns, prediction):
            assert market_arg is market
            assert now_ns == CLOSE - 240 * NS
            events.append("gate")
            return final

    class FinalWriter:
        def save(self, value, *, market_close_ts_ns):
            assert value is final
            assert market_close_ts_ns == CLOSE
            events.append("immutable_final_saved")
            return Path("final.json")

    class ContinuousWriter:
        def append(self, value):
            assert value is prediction
            events.append("continuous_prediction_saved")

    result, saved_path = persist_prediction_tick(
        market, prediction, now_ns=CLOSE - 240 * NS,
        final_gate=Gate(), final_writer=FinalWriter(),
        prediction_writer=ContinuousWriter(),
    )
    assert result is final
    assert saved_path == Path("final.json")
    assert events == [
        "gate", "immutable_final_saved", "continuous_prediction_saved"
    ]


def test_checkpoint_lock_survives_failure_of_diagnostics_append():
    from kalshi_edge.bootstrap.live import persist_prediction_tick

    events = []
    market = SimpleNamespace(ticker="KXBTC15M-TEST", close_ts_ns=CLOSE)
    prediction = SimpleNamespace(prediction_ts_ns=CLOSE - 240 * NS)

    class Gate:
        def evaluate(self, market_arg, *, now_ns, prediction):
            events.append("gate")
            return SimpleNamespace(market_ticker=market.ticker)

    class FinalWriter:
        def save(self, value, *, market_close_ts_ns):
            events.append("saved")
            return Path("final.json")

    class FailedContinuousWriter:
        def append(self, value):
            events.append("continuous_io_failed")
            raise OSError("Disk write failed")

    with pytest.raises(OSError, match="Disk write failed"):
        persist_prediction_tick(
            market, prediction, now_ns=CLOSE - 240 * NS,
            final_gate=Gate(), final_writer=FinalWriter(),
            prediction_writer=FailedContinuousWriter(),
        )
    assert events == ["gate", "saved", "continuous_io_failed"]


def test_live_prediction_loop_uses_checkpoint_first_persistence():
    import inspect
    from kalshi_edge.bootstrap.live import _run_live_async
    code = inspect.getsource(_run_live_async)
    assert "persist_prediction_tick(" in code
    assert "writer.append(prediction)" not in code


def test_fitted_multisignal_adjusts_real_480_checkpoint_probability_and_audit_fields():
    from kalshi_edge.bootstrap.signal_fusion_480 import FEATURE_NAMES, FusionModel
    from kalshi_edge.bootstrap.live import LivePredictor
    from kalshi_edge.bootstrap.final_forecast import FinalForecastGate

    now = CLOSE - 480 * NS
    state = _healthy_state(now)
    # A strictly causal and nonconstant BRTI series supplies the existing flip z.
    state.brti_observations = [
        BRTIObservation(source_ts_ns=now - (95 - i) * NS,
                        value=60_000.1 + (i % 7) * 0.31)
        for i in range(95)
    ]
    state.latest_brti_ts_ns = now - NS
    predictor = _predictor(state)
    bundle_hash = predictor.model_hash
    predictor._signal_fusion = FusionModel.build(
        model_hash=bundle_hash,
        means=(0.0,) * len(FEATURE_NAMES),
        scales=(1.0,) * len(FEATURE_NAMES),
        coefficients=(0.3,) * len(FEATURE_NAMES),
        intercept=0.,
        fit_markets=240,
        calibration_markets=80,
        evaluation_markets=100,
        evaluation={"brier_improvement": .001},
        training_through_ts_ns=OPEN - NS,
    )
    result = predictor.predict(now)
    assert result.status == "OK"
    assert result.unfused_p_yes == pytest.approx(0.66)
    assert result.fusion_hash == predictor._signal_fusion.sha256
    assert result.p_yes != pytest.approx(0.66)
    assert result.final_probability == pytest.approx(result.p_yes)
    assert result.confidence == pytest.approx(2 * abs(result.p_yes - .5))
    final = FinalForecastGate().evaluate(state.market, now_ns=now, prediction=result)
    assert final is not None
    assert final.fusion_hash == result.fusion_hash
    assert final.unfused_p_yes == pytest.approx(.66)


def test_fusion_missing_verified_brti_risk_falls_back_without_fabricating():
    from kalshi_edge.bootstrap.signal_fusion_480 import FEATURE_NAMES, FusionModel
    now = CLOSE - 480 * NS
    state = _healthy_state(now)
    predictor = _predictor(state)
    predictor._signal_fusion = FusionModel.build(
        model_hash=predictor.model_hash,
        means=(0.0,) * len(FEATURE_NAMES),
        scales=(1.0,) * len(FEATURE_NAMES),
        coefficients=(0.3,) * len(FEATURE_NAMES),
        intercept=0.,
        fit_markets=240, calibration_markets=80, evaluation_markets=100,
        evaluation={"brier_improvement": .001}, training_through_ts_ns=OPEN - NS,
    )
    result = predictor.predict(now)
    assert result.status == "OK"
    assert result.p_yes == pytest.approx(.66)
    assert result.fusion_hash is None
    assert result.unfused_p_yes is None


def test_published_average_is_display_diagnostic_not_model_input():
    now = CLOSE - 120 * NS
    state = _healthy_state(now)
    original = _predictor(state).predict(now)
    state.brti_observations[-1] = state.latest_brti.model_copy(
        update={"trailing_average": 59_950.0})
    result = _predictor(state).predict(now)
    assert result.status == "OK"
    assert result.brti_value == original.brti_value
    assert result.brti_trailing_average == 59_950.0
    assert result.p_yes == original.p_yes
    assert result.predicted_side == original.predicted_side


def test_fresh_one_sided_book_does_not_disable_forecast():
    now = CLOSE - 120 * NS
    state = _healthy_state(now)
    state.update_kalshi(LiveQuote(market_ticker="KXBTC15M-TEST",
                                source_ts_ns=now, yes_bid=.999, yes_ask=None))
    result = _predictor(state).predict(now)
    assert result.status == "OK"
    assert result.feed_quality.healthy
    assert result.kalshi_yes_bid == .999
    assert result.kalshi_yes_ask is None
    assert result.brti_source_ts_ns == now - NS


def test_no_book_still_preserves_fresh_brti_diagnostic():
    now = CLOSE - 120 * NS
    state = _healthy_state(now)
    state.quotes.clear()
    state.latest_quote_ts_ns = None
    result = _predictor(state).predict(now)
    assert result.status == "OK"
    assert result.kalshi_yes_bid is None
    assert result.kalshi_yes_ask is None
    assert result.brti_source_ts_ns == now - NS


def test_failed_prediction_does_not_erase_independent_brti_timestamp():
    now = CLOSE - 120 * NS
    state = _healthy_state(now)
    state.latest_binance_ts_ns = now - 10 * NS
    result = _predictor(state).predict(now)
    assert result.status == "NO_PREDICTION"
    assert result.brti_source_ts_ns == now - NS
    assert result.brti_value == 60001.
