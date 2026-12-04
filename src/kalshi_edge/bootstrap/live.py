from __future__ import annotations

"""Isolated, read-only live inference for the promoted bootstrap model."""

import asyncio
import json
import math
import os
import pickle
import statistics
import time
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from pydantic import Field

from ..config import CollectorSettings
from . import artifact, evaluate, features, structural, training
from .binance_history import BinanceBar
from .config import BootstrapSettings
from .final_forecast import FinalForecastGate, FinalForecastWriter
from .live_binance import BinanceLiveFeed
from .live_kalshi import BRTIObservation, KalshiLiveFeed, LiveMarket, LiveQuote, LiveTrade, MarketLifecycle
from .types import FeedQuality, FeatureRow, MarketLabel, PredictionRecord
from .v6_risk import compute_brti_strike_risk
from .v61_shadow_policy import POLICY_ID, risk_adjusted_shadow_probability
from .signal_fusion_480 import FusionError, build_signal_vector, load_active_fusion


NS = 1_000_000_000
FINAL_MINUTE_SECONDS = 60


class LiveModelError(RuntimeError):
    """Raised when the promoted live model cannot be verified safely."""


class LiveStateError(RuntimeError):
    """Raised when a causal live feature row cannot be constructed."""


class LivePredictionRecord(PredictionRecord):
    strike: float | None = None
    market_stream_epoch: int | None = Field(default=None, ge=0)
    seconds_remaining: float | None = Field(default=None, ge=0.0)
    kalshi_yes_bid: float | None = Field(default=None, ge=0.0, le=1.0)
    kalshi_yes_ask: float | None = Field(default=None, ge=0.0, le=1.0)
    kalshi_yes_bid_depth: float | None = Field(default=None, ge=0.0)
    kalshi_yes_ask_depth: float | None = Field(default=None, ge=0.0)
    kalshi_taker_signed_volume_10s: float | None = None
    kalshi_taker_total_volume_10s: float | None = Field(default=None, ge=0.0)
    kalshi_prior: float | None = Field(default=None, ge=0.0, le=1.0)
    brti_value: float | None = Field(default=None, gt=0.0)
    brti_trailing_average: float | None = Field(default=None, gt=0.0, allow_inf_nan=False)
    btc_reference: float | None = Field(default=None, gt=0.0)
    brti_source_ts_ns: int | None = Field(default=None, gt=0)
    binance_source_ts_ns: int | None = Field(default=None, gt=0)
    brti_binance_gap_bps: float | None = None
    brti_shadow_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    brti_shadow_expected_move_pct: float | None = Field(default=None, ge=0.0)
    brti_shadow_risk_ratio: float | None = Field(default=None, ge=0.0)
    brti_shadow_risk_sigma: float | None = Field(default=None, ge=0.0)
    brti_shadow_risk_observed_seconds: float | None = Field(default=None, ge=0.0)
    brti_shadow_risk_observation_count: int | None = Field(default=None, ge=0)
    v61_shadow_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    v61_shadow_policy: str | None = None
    structural_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    ml_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    residual_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    final_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    # Only populated when independently validated 480s fusion was applied.
    unfused_p_yes: float | None = Field(default=None, ge=0.0, le=1.0)
    fusion_hash: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    component_disagreement: float | None = Field(default=None, ge=0.0, le=1.0)
    volatility_analytic_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    volatility_expected_move_pct: float | None = Field(default=None, ge=0.0)
    volatility_weight: float | None = Field(default=None, ge=0.0, le=1.0)
    model_version: str | None = None


def load_default_bundle(root: Path) -> artifact.ModelBundle:
    """Load only the Task-8 promoted/default hash-addressed model bundle."""
    root = root.resolve()
    pointer_path = root / "models" / "default.json"
    try:
        pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
        relative = str(pointer["path"])
        expected_hash = str(pointer["bundle_sha256"]).lower()
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise LiveModelError("no valid promoted default model pointer exists") from exc
    if len(expected_hash) != 64 or any(char not in "0123456789abcdef" for char in expected_hash):
        raise LiveModelError("default model pointer has invalid bundle hash")

    promoted_root = (root / "models" / "promoted").resolve()
    path = (root / relative).resolve()
    if promoted_root not in path.parents:
        raise LiveModelError("default model pointer does not target the promoted model directory")
    try:
        bundle = artifact.load_model_bundle(path)
    except Exception as exc:
        raise LiveModelError("promoted default model failed hash verification") from exc
    if bundle.stage != "promoted":
        raise LiveModelError("live inference accepts promoted model bundles only")
    if bundle.bundle_sha256 != expected_hash:
        raise LiveModelError("default pointer hash does not match promoted bundle")
    if bundle.source_experiment_sha256 is None or bundle.promotion_rule is None:
        raise LiveModelError("promoted bundle lacks Task-8 promotion provenance")
    if bundle.model_version != training.MODEL_VERSION:
        raise LiveModelError("promoted model version is obsolete; rebuild the dataset and train a new experiment")
    if bundle.feature_schema_version != training.FEATURE_SCHEMA_VERSION:
        raise LiveModelError("promoted feature schema is obsolete; rebuild the dataset and train a new experiment")
    if bundle.promotion_rule == evaluate.MANUAL_OVERRIDE_RULE_ID:
        # This was never accepted by the automatic lockbox promotion policy.
        # Retain failure provenance in the hash-sealed bundle for auditing.
        if (not bundle.promotion_reason_codes
                or not set(bundle.promotion_reason_codes).issubset(
                    evaluate.MANUAL_ALLOWED_REJECTION_REASONS
                )):
            raise LiveModelError("manually promoted model lacks allowable rejection provenance")
    elif bundle.promotion_rule not in (evaluate.PROMOTION_RULE_ID, evaluate.LEGACY_PROMOTION_RULE_ID):
        raise LiveModelError("promoted model uses an obsolete promotion rule and cannot be used for live inference")
    return bundle


def load_default_model(root: Path) -> tuple[artifact.ModelBundle, training.FittedBootstrapPipeline]:
    bundle = load_default_bundle(root)
    try:
        payload = artifact.serialized_pipeline_bytes(bundle)
        pipeline = pickle.loads(payload)
    except Exception as exc:
        raise LiveModelError("promoted model pipeline could not be loaded") from exc
    if not isinstance(pipeline, training.FittedBootstrapPipeline):
        raise LiveModelError("promoted bundle contains an unexpected pipeline type")
    return bundle, pipeline


@dataclass
class _MinuteTradeSummary:
    """Finalized only when its UTC minute is strictly before the checkpoint."""

    last: LiveTrade
    high: float
    low: float
    volume: float


class LiveFeatureState:
    """Bounded, causally available live observations and minute candle rollups."""

    def __init__(self) -> None:
        self.market: LiveMarket | None = None
        self.market_stream_epoch = 0
        # Only the latest book quote is needed for immediate market health.
        # Fixed event-count limits truncate previous minutes at fast delta rates.
        self.quotes: list[LiveQuote] = []
        self._minute_quote_closes: dict[int, LiveQuote] = {}
        # Keep *all trades within the 300-second model-flow horizon*,
        # regardless of burst rate, and aggregate full-market minute candles.
        self.trades: deque[LiveTrade] = deque()
        self._minute_trade_summaries: dict[int, _MinuteTradeSummary] = {}
        self.binance_bars: list[BinanceBar] = []
        self.brti_observations: list[BRTIObservation] = []
        self.latest_quote_ts_ns: int | None = None
        self.latest_binance_ts_ns: int | None = None
        self.latest_brti_ts_ns: int | None = None
        self.invalid_reason: str | None = None

    @property
    def latest_quote(self) -> LiveQuote | None:
        return self.quotes[-1] if self.quotes else None

    @property
    def latest_bar(self) -> BinanceBar | None:
        return self.binance_bars[-1] if self.binance_bars else None

    @property
    def latest_brti(self) -> BRTIObservation | None:
        return self.brti_observations[-1] if self.brti_observations else None

    def update_market(self, market: LiveMarket) -> None:
        if market.close_ts_ns <= market.open_ts_ns or market.strike <= 0.0 or not math.isfinite(market.strike):
            self.invalid_reason = "UNREADABLE_STRIKE"
            return
        # LiveMarket is emitted on each fresh Kalshi WebSocket subscription,
        # including reconnections to the SAME ticker. Old book/trade/BRTI
        # observations cannot be safely joined across a lost connection.
        # Clear the latched error only because we discard all old feed state
        # and require fresh snapshots/observations before new predictions.
        self.market_stream_epoch += 1
        self.quotes.clear()
        self._minute_quote_closes.clear()
        self.trades.clear()
        self._minute_trade_summaries.clear()
        self.brti_observations.clear()
        self.latest_quote_ts_ns = None
        self.latest_brti_ts_ns = None
        self.invalid_reason = None
        self.market = market

    def update_kalshi(self, event: LiveQuote | LiveTrade | MarketLifecycle) -> None:
        if isinstance(event, LiveQuote):
            if self.market is not None and event.market_ticker != self.market.ticker:
                self.invalid_reason = "KALSHI_TICKER_MISMATCH"
                return
            if event.yes_bid is not None and event.yes_ask is not None and event.yes_bid > event.yes_ask + 1e-12:
                self.invalid_reason = "INCONSISTENT_KALSHI_QUOTE"
                return
            if self.latest_quote_ts_ns is not None and event.source_ts_ns < self.latest_quote_ts_ns:
                self.invalid_reason = "OUT_OF_ORDER_KALSHI_BOOK"
                return
            # A transient crossed book should block inference while crossed,
            # but must not poison the remainder of the market after recovery.
            # Other integrity errors (e.g. out-of-order data) remain latched.
            if self.invalid_reason == "INCONSISTENT_KALSHI_QUOTE":
                self.invalid_reason = None
            minute_end_ns = (event.source_ts_ns // (60 * NS) + 1) * 60 * NS
            self._minute_quote_closes[minute_end_ns] = event
            # O(1) book-state storage even under thousands of updates/second.
            self.quotes[:] = [event]
            self.latest_quote_ts_ns = event.source_ts_ns
            return

        if isinstance(event, LiveTrade):
            if self.market is not None and event.market_ticker != self.market.ticker:
                self.invalid_reason = "KALSHI_TICKER_MISMATCH"
                return
            if self.trades and event.source_ts_ns < self.trades[-1].source_ts_ns:
                self.invalid_reason = "OUT_OF_ORDER_KALSHI_TRADE"
                return
            self.trades.append(event)
            # 300-second flow features require time-window retention, not a
            # fixed number of trades. Prune at the incoming event timestamp.
            cutoff_ns = event.source_ts_ns - 300 * NS
            while len(self.trades) > 1 and self.trades[0].source_ts_ns < cutoff_ns:
                self.trades.popleft()
            minute_end_ns = (event.source_ts_ns // (60 * NS) + 1) * 60 * NS
            summary = self._minute_trade_summaries.get(minute_end_ns)
            if summary is None:
                self._minute_trade_summaries[minute_end_ns] = _MinuteTradeSummary(
                    last=event,
                    high=event.yes_price,
                    low=event.yes_price,
                    volume=event.count,
                )
            else:
                summary.last = event
                summary.high = max(summary.high, event.yes_price)
                summary.low = min(summary.low, event.yes_price)
                summary.volume += event.count
            return

        if isinstance(event, MarketLifecycle):
            if self.market is None or event.market_ticker != self.market.ticker:
                return
            if event.floor_strike is not None:
                self.market = self.market.model_copy(update={"strike": event.floor_strike})
            if event.event_type in {"deactivated", "determined", "settled"}:
                self.market = None
            return

        raise TypeError("unsupported Kalshi live event")

    def recent_taker_flow(self, now_ns: int, *, seconds: int = 10) -> tuple[float, float]:
        """Signed aggressor volume observed in a causal recent interval.

        Existing 300-second deque is chronologically ordered and already
        pruned on updates. Reverse-traverse only until the window boundary;
        skip future timestamps rather than silently using a later fill.
        """
        if not 0 < seconds <= 300:
            raise ValueError("trade flow horizon must be within 300 seconds")
        cutoff = now_ns - seconds * NS
        signed = total = 0.0
        for trade in reversed(self.trades):
            if trade.source_ts_ns < cutoff:
                break
            if trade.source_ts_ns > now_ns or (
                self.market is not None and trade.market_ticker != self.market.ticker
            ):
                continue
            total += trade.count
            signed += trade.count if trade.taker_side == "yes" else -trade.count
        return signed, total

    def update_binance(self, bar: BinanceBar) -> None:
        if self.latest_binance_ts_ns is not None:
            if bar.completed_ts_ns < self.latest_binance_ts_ns:
                self.invalid_reason = "OUT_OF_ORDER_BINANCE"
                return
            if bar.completed_ts_ns == self.latest_binance_ts_ns:
                if bar != self.binance_bars[-1]:
                    self.invalid_reason = "AMBIGUOUS_BINANCE_BAR"
                return
        self.binance_bars.append(bar)
        self.binance_bars = self.binance_bars[-1800:]
        self.latest_binance_ts_ns = bar.completed_ts_ns

    def update_brti(self, observation: BRTIObservation) -> None:
        if self.latest_brti_ts_ns is not None and observation.source_ts_ns <= self.latest_brti_ts_ns:
            # Preserve the observation so final-minute grouping can explicitly detect
            # duplicate/ambiguous seconds, but mark impossible timestamp ordering.
            self.invalid_reason = "AMBIGUOUS_BRTI_ORDERING"
        self.brti_observations.append(observation)
        self.brti_observations = self.brti_observations[-240:]
        self.latest_brti_ts_ns = max(self.latest_brti_ts_ns or 0, observation.source_ts_ns)

    def _completed_candles(self, now_ns: int) -> tuple[features.HistoricalKalshiCandle, ...]:
        if self.market is None:
            return ()
        # Aggregated online: no raw quote/trade count cap can silently erase
        # the last completed candle during a high-volume 15-minute market.
        # Preserve the historical strict end < checkpoint eligibility rule.
        minute_ends = sorted(set(self._minute_quote_closes) | set(self._minute_trade_summaries))
        output: list[features.HistoricalKalshiCandle] = []
        for end_ns in minute_ends:
            if end_ns >= now_ns:
                continue
            quote = self._minute_quote_closes.get(end_ns)
            summary = self._minute_trade_summaries.get(end_ns)
            output.append(
                features.HistoricalKalshiCandle(
                    end_ts_ns=end_ns,
                    yes_bid_close=None if quote is None else quote.yes_bid,
                    yes_ask_close=None if quote is None else quote.yes_ask,
                    price_close=None if summary is None else summary.last.yes_price,
                    price_high=None if summary is None else summary.high,
                    price_low=None if summary is None else summary.low,
                    volume=0.0 if summary is None else summary.volume,
                    open_interest=self.market.open_interest,
                )
            )
        return tuple(output)

    def feature_row(self, now_ns: int) -> FeatureRow:
        market = self.market
        if market is None:
            raise LiveStateError("active market is unavailable")
        if not (market.open_ts_ns <= now_ns <= market.close_ts_ns):
            raise LiveStateError("prediction timestamp is outside active market")
        if not self.binance_bars:
            raise LiveStateError("Binance history is unavailable")
        historical_trades = tuple(
            features.HistoricalKalshiTrade(
                ts_ns=trade.source_ts_ns,
                yes_price=trade.yes_price,
                count=trade.count,
                taker_side=trade.taker_side,
            )
            for trade in self.trades
            if trade.market_ticker == market.ticker and trade.source_ts_ns <= now_ns
        )
        label = MarketLabel(
            ticker=market.ticker,
            strike=market.strike,
            strike_type="greater",
            yes_is_above=True,
            result="no",
            settlement_value=market.strike,
            open_ts_ns=market.open_ts_ns,
            close_ts_ns=market.close_ts_ns,
        )
        try:
            return features.build_feature_row(
                label,
                now_ns,
                features.HistoricalKalshiState(
                    trades=historical_trades,
                    candles=self._completed_candles(now_ns),
                ),
                features.HistoricalBTCState(bars=tuple(bar for bar in self.binance_bars if bar.completed_ts_ns <= now_ns)),
            )
        except Exception as exc:
            raise LiveStateError("could not construct causal live feature row") from exc

    def final_minute_state(self, now_ns: int, feature_row: FeatureRow) -> structural.FinalMinuteState:
        market = self.market
        if market is None:
            raise LiveStateError("active market is unavailable")
        final_start = market.close_ts_ns - FINAL_MINUTE_SECONDS * NS
        if now_ns < final_start or now_ns > market.close_ts_ns:
            raise LiveStateError("final-minute state requested outside final minute")
        elapsed = min(60, max(0, math.ceil((now_ns - final_start) / NS)))
        by_second: dict[int, list[BRTIObservation]] = {}
        for observation in self.brti_observations:
            if not (final_start <= observation.source_ts_ns < now_ns):
                continue
            second = int((observation.source_ts_ns - final_start) // NS)
            if 0 <= second < 60:
                by_second.setdefault(second, []).append(observation)
        if any(len(values) != 1 for values in by_second.values()):
            raise LiveStateError("AMBIGUOUS_FINAL_MINUTE_BRTI")
        if set(by_second) != set(range(elapsed)):
            raise LiveStateError("INCOMPLETE_FINAL_MINUTE_BRTI")
        ordered = tuple(
            structural.FinalMinuteObservation(
                second_index=second,
                value=by_second[second][0].value,
                source_ts_ns=by_second[second][0].source_ts_ns,
            )
            for second in range(elapsed)
        )
        current = ordered[-1].value if ordered else (self.latest_brti.value if self.latest_brti is not None else 0.0)
        if current <= 0.0:
            raise LiveStateError("INCOMPLETE_FINAL_MINUTE_BRTI")
        return structural.FinalMinuteState(
            strike=market.strike,
            current_value=current,
            volatility_per_second=max(0.0, float(feature_row.features.get("btc_realized_vol_60s", 0.0))),
            elapsed_observations=elapsed,
            observations=ordered,
        )


class LivePredictor:
    def __init__(
        self,
        *,
        state: LiveFeatureState,
        bundle: artifact.ModelBundle,
        pipeline: object,
        settings: BootstrapSettings,
    ) -> None:
        if bundle.stage != "promoted":
            raise LiveModelError("live predictor accepts promoted model bundles only")
        if bundle.source_experiment_sha256 is None or bundle.promotion_rule is None:
            raise LiveModelError("promoted bundle lacks Task-8 promotion provenance")
        if bundle.bundle_sha256 is None:
            raise LiveModelError("promoted bundle is not hash-sealed")
        if artifact.bundle_sha256(bundle) != bundle.bundle_sha256:
            raise LiveModelError("promoted bundle failed content-hash verification")

        self.state = state
        self.bundle = bundle
        self.pipeline = pipeline
        self.settings = settings
        self.model_hash = bundle.bundle_sha256
        self._model_feature_mismatch = tuple(bundle.feature_names) != tuple(getattr(pipeline, "required_feature_names", ()))
        try:
            self._signal_fusion = load_active_fusion(settings.bootstrap_dir, self.model_hash)
        except FusionError as exc:
            # A corrupted or spoofed deployment must not quietly alter trades.
            raise LiveModelError("Invalid active multi-signal fusion artifact") from exc

    def _quality(self, now_ns: int, reasons: Sequence[str] = ()) -> FeedQuality:
        kalshi_stale = None if self.state.latest_quote_ts_ns is None else max(0.0, (now_ns - self.state.latest_quote_ts_ns) / NS)
        binance_stale = None if self.state.latest_binance_ts_ns is None else max(0.0, (now_ns - self.state.latest_binance_ts_ns) / NS)
        brti_stale = None if self.state.latest_brti_ts_ns is None else max(0.0, (now_ns - self.state.latest_brti_ts_ns) / NS)
        return FeedQuality(
            healthy=not reasons,
            reasons=tuple(reasons),
            kalshi_stale_seconds=kalshi_stale,
            binance_stale_seconds=binance_stale,
            brti_stale_seconds=brti_stale,
        )

    def _no_prediction(self, now_ns: int, reason: str) -> LivePredictionRecord:
        market = self.state.market
        quote = self.state.latest_quote
        brti = self.state.latest_brti
        bar = self.state.latest_bar
        return LivePredictionRecord(
            prediction_ts_ns=now_ns,
            market_ticker=None if market is None else market.ticker,
            status="NO_PREDICTION",
            feed_quality=self._quality(now_ns, (reason,)),
            model_hash=self.model_hash,
            reason=reason,
            strike=None if market is None else market.strike,
            market_stream_epoch=self.state.market_stream_epoch,
            seconds_remaining=None if market is None else max(0.0, (market.close_ts_ns - now_ns) / NS),
            kalshi_yes_bid=None if quote is None else quote.yes_bid,
            kalshi_yes_ask=None if quote is None else quote.yes_ask,
            brti_value=None if brti is None else brti.value,
            brti_trailing_average=None if brti is None else brti.trailing_average,
            brti_source_ts_ns=self.state.latest_brti_ts_ns if brti is not None else None,
            binance_source_ts_ns=self.state.latest_binance_ts_ns if bar is not None else None,
            btc_reference=None if bar is None else bar.close,
            model_version=self.bundle.model_version,
        )

    @staticmethod
    def _prior(row: FeatureRow) -> float:
        f = row.features
        if f.get("kalshi_quote_available", 0.0) > 0.0:
            value = f.get("kalshi_mid")
            if value is not None and math.isfinite(value) and 0.0 <= value <= 1.0:
                return float(value)
        if f.get("kalshi_trade_available", 0.0) > 0.0:
            value = f.get("kalshi_last_trade_yes")
            if value is not None and math.isfinite(value) and 0.0 <= value <= 1.0:
                return float(value)
        return 0.5

    def _manual_final_minute_predictions(self, row: FeatureRow, now_ns: int) -> dict[str, float]:
        pipeline = self.pipeline
        x = [[float(row.features[name]) for name in pipeline.outcome_feature_names]]
        historical = float(pipeline.outcome_model.predict_proba(x)[0][1])
        logistic = float(pipeline.logistic_model.predict_proba(x)[0][1])
        prior = self._prior(row)
        final_state = self.state.final_minute_state(now_ns, row)
        structural_p = float(pipeline.structural_model.predict_final_minute(final_state))
        residual = float(pipeline.residual_model.predict(x, [prior])[0])
        components = {
            "kalshi_prior": [prior],
            "historical_ml": [historical],
            "structural": [structural_p],
            "residual_corrected": [residual],
        }
        active = {name: values for name, values in components.items() if pipeline.stacker.weights.get(name, 0.0) > 0.0}
        raw = float(pipeline.stacker.predict(active)[0])
        candidate = float(pipeline.calibrator.predict([raw])[0])
        return {
            "candidate": candidate,
            "kalshi_prior": prior,
            "structural": structural_p,
            "logistic": logistic,
            "historical_ml": historical,
            "residual_corrected": residual,
        }

    def predict(self, now_ns: int) -> LivePredictionRecord:
        if self._model_feature_mismatch:
            return self._no_prediction(now_ns, "PROMOTED_MODEL_FEATURE_MISMATCH")
        if self.state.invalid_reason is not None:
            reason = self.state.invalid_reason
            if reason.startswith("AMBIGUOUS_BRTI") and self.state.market is not None and now_ns >= self.state.market.close_ts_ns - 60 * NS:
                reason = "AMBIGUOUS_FINAL_MINUTE_BRTI"
            return self._no_prediction(now_ns, reason)
        market = self.state.market
        if market is None:
            return self._no_prediction(now_ns, "MISSING_ACTIVE_MARKET")
        if not math.isfinite(market.strike) or market.strike <= 0.0:
            return self._no_prediction(now_ns, "UNREADABLE_STRIKE")
        if not (market.open_ts_ns <= now_ns < market.close_ts_ns):
            return self._no_prediction(now_ns, "NO_ACTIVE_MARKET_AT_TIMESTAMP")

        quote = self.state.latest_quote
        # A missing side or an empty book is not a missing Bitcoin reference.
        # The pipeline has causal completed-candle/trade availability features.
        # Keep integrity checks; never manufacture an executable quote.
        if quote is not None:
            if self.state.latest_quote_ts_ns is None or now_ns < self.state.latest_quote_ts_ns:
                return self._no_prediction(now_ns, "INCONSISTENT_KALSHI_TIMESTAMP")
            two_sided = quote.yes_bid is not None and quote.yes_ask is not None
            if two_sided and quote.yes_bid > quote.yes_ask:
                return self._no_prediction(now_ns, "INCONSISTENT_KALSHI_QUOTE")
            if (now_ns - self.state.latest_quote_ts_ns) / NS > self.settings.kalshi_stale_seconds:
                if two_sided:
                    return self._no_prediction(now_ns, "STALE_KALSHI_BOOK")
                # Expired one-sided price is not actionable.
                quote = None

        if self.state.latest_bar is None or self.state.latest_binance_ts_ns is None:
            return self._no_prediction(now_ns, "MISSING_BINANCE")
        if now_ns < self.state.latest_binance_ts_ns:
            return self._no_prediction(now_ns, "INCONSISTENT_BINANCE_TIMESTAMP")
        if (now_ns - self.state.latest_binance_ts_ns) / NS > self.settings.binance_stale_seconds:
            return self._no_prediction(now_ns, "STALE_BINANCE")

        if self.state.latest_brti is None or self.state.latest_brti_ts_ns is None:
            return self._no_prediction(now_ns, "MISSING_BRTI")
        if now_ns < self.state.latest_brti_ts_ns:
            return self._no_prediction(now_ns, "INCONSISTENT_BRTI_TIMESTAMP")
        if (now_ns - self.state.latest_brti_ts_ns) / NS > self.settings.kalshi_stale_seconds:
            return self._no_prediction(now_ns, "STALE_BRTI")

        try:
            full_row = self.state.feature_row(now_ns)
        except LiveStateError:
            return self._no_prediction(now_ns, "FEATURE_CONSTRUCTION_FAILED")
        missing = [name for name in self.bundle.feature_names if name not in full_row.features]
        if missing:
            return self._no_prediction(now_ns, "FEATURE_SCHEMA_MISMATCH")
        row = full_row.model_copy(update={"features": {name: full_row.features[name] for name in self.bundle.feature_names}})

        seconds_remaining = (market.close_ts_ns - now_ns) / NS
        try:
            if seconds_remaining < 60.0:
                values = self._manual_final_minute_predictions(row, now_ns)
            else:
                output = self.pipeline.predict([row])
                values = {name: float(vector[0]) for name, vector in output.items()}
        except LiveStateError as exc:
            reason = str(exc)
            if reason in {"AMBIGUOUS_FINAL_MINUTE_BRTI", "INCOMPLETE_FINAL_MINUTE_BRTI"}:
                return self._no_prediction(now_ns, reason)
            return self._no_prediction(now_ns, "LIVE_INFERENCE_INPUT_FAILED")
        except Exception:
            return self._no_prediction(now_ns, "LIVE_INFERENCE_FAILED")

        required_outputs = ("candidate", "kalshi_prior", "structural", "historical_ml", "residual_corrected")
        if any(name not in values or not math.isfinite(values[name]) or not 0.0 <= values[name] <= 1.0 for name in required_outputs):
            return self._no_prediction(now_ns, "INVALID_MODEL_OUTPUT")
        p_yes = min(1.0, max(0.0, values["candidate"]))
        components = [values[name] for name in ("kalshi_prior", "structural", "historical_ml", "residual_corrected")]
        disagreement = max(components) - min(components)
        confidence = min(1.0, 2.0 * abs(p_yes - 0.5))
        from .volatility import analytic_estimate
        overlay = getattr(self.pipeline, "volatility_overlay", None)
        vol_estimate = analytic_estimate(full_row.features) if overlay is not None and seconds_remaining >= 60 else None

        # Independent, read-only V6 shadow estimate.
        # BRTI replaces Binance as the starting settlement reference.
        # Binance realized volatility remains an experimental proxy.
        brti_shadow = (
            analytic_estimate({
                **full_row.features,
                "btc_close": self.state.latest_brti.value,
            })
            if seconds_remaining >= 60.0 else None
        )
        # Causal BRTI near-strike diagnostic. The live final-forecast gate
        # uses this normalized distance to veto high coin-flip risk at 480s;
        # the promoted direction model and its probabilities stay unchanged.
        # The feature filters out observations after now_ns.
        shadow_risk = (
            compute_brti_strike_risk(
                [(item.source_ts_ns, item.value) for item in self.state.brti_observations],
                checkpoint_ts_ns=now_ns,
                brti_value=self.state.latest_brti.value,
                strike=market.strike,
                seconds_remaining=seconds_remaining,
            )
            if seconds_remaining >= 60.0 else None
        )

        # Frozen, research-only confidence shrinker. Not a fitted calibrator.
        # It does not replace V5 p_yes or control the live coin-flip veto.
        v61_shadow_p = risk_adjusted_shadow_probability(
            None if brti_shadow is None else brti_shadow.probability_above,
            None if shadow_risk is None else shadow_risk.adjusted_distance,
        )

        # Only a fitted, independently validated signal model may adjust the
        # 480s probability. No challenger, shadow, or ad-hoc signal weights.
        # Never apply 480s coefficients at other horizons or impute BRTI.
        unfused_p_yes = None
        fusion_hash = None
        if (
            self._signal_fusion is not None
            and 479.0 <= seconds_remaining <= 482.0
            and shadow_risk is not None
            and self.state.latest_brti_ts_ns is not None
            and self.state.latest_binance_ts_ns is not None
            and 0 <= now_ns - self.state.latest_brti_ts_ns <= 5 * NS
            and 0 <= now_ns - self.state.latest_binance_ts_ns <= 5 * NS
            and full_row.source_max_ts_ns.get("binance") == self.state.latest_binance_ts_ns
        ):
            evidence = {
                **full_row.features,
                "brti_distance_to_strike_bps": (
                    (self.state.latest_brti.value - market.strike) / market.strike * 10_000.0
                ),
                "brti_binance_gap_bps": (
                    (self.state.latest_brti.value - self.state.latest_bar.close)
                    / market.strike * 10_000.0
                ),
            }
            vector = build_signal_vector(
                p_yes, evidence, risk_z=shadow_risk.adjusted_distance,
            )
            if vector is not None:
                try:
                    new_probability = self._signal_fusion.predict(vector)
                except FusionError:
                    return self._no_prediction(now_ns, "INVALID_FUSION_SCORE")
                if not math.isfinite(new_probability) or not 0 <= new_probability <= 1:
                    return self._no_prediction(now_ns, "INVALID_FUSION_SCORE")
                unfused_p_yes = p_yes
                p_yes = new_probability
                fusion_hash = self._signal_fusion.sha256
        confidence = min(1.0, 2.0 * abs(p_yes - 0.5))

        flow_signed, flow_total = self.state.recent_taker_flow(now_ns)
        return LivePredictionRecord(
            prediction_ts_ns=now_ns,
            market_ticker=market.ticker,
            status="OK",
            p_yes=p_yes,
            p_no=1.0 - p_yes,
            predicted_side="ABOVE" if p_yes >= 0.5 else "BELOW",
            feed_quality=self._quality(now_ns),
            model_hash=self.model_hash,
            reason=None,
            strike=market.strike,
            market_stream_epoch=self.state.market_stream_epoch,
            seconds_remaining=seconds_remaining,
            kalshi_yes_bid=None if quote is None else quote.yes_bid,
            kalshi_yes_ask=None if quote is None else quote.yes_ask,
            kalshi_yes_bid_depth=None if quote is None else quote.yes_bid_depth,
            kalshi_yes_ask_depth=None if quote is None else quote.yes_ask_depth,
            kalshi_taker_signed_volume_10s=flow_signed,
            kalshi_taker_total_volume_10s=flow_total,
            kalshi_prior=values["kalshi_prior"],
            brti_value=self.state.latest_brti.value,
            brti_trailing_average=self.state.latest_brti.trailing_average,
            btc_reference=self.state.latest_bar.close,
            brti_source_ts_ns=self.state.latest_brti_ts_ns,
            binance_source_ts_ns=self.state.latest_binance_ts_ns,
            brti_binance_gap_bps=(
                (self.state.latest_brti.value - self.state.latest_bar.close)
                / market.strike * 10_000.0
            ),
            brti_shadow_probability=(
                None if brti_shadow is None
                else brti_shadow.probability_above
            ),
            brti_shadow_expected_move_pct=(
                None if brti_shadow is None
                else brti_shadow.expected_move_pct
            ),
            structural_probability=values["structural"],
            ml_probability=values["historical_ml"],
            residual_probability=values["residual_corrected"],
            final_probability=p_yes,
            unfused_p_yes=unfused_p_yes,
            fusion_hash=fusion_hash,
            confidence=confidence,
            component_disagreement=disagreement,
            brti_shadow_risk_ratio=None if shadow_risk is None else shadow_risk.adjusted_distance,
            brti_shadow_risk_sigma=None if shadow_risk is None else shadow_risk.sigma_per_sqrt_second,
            brti_shadow_risk_observed_seconds=None if shadow_risk is None else shadow_risk.observed_seconds,
            brti_shadow_risk_observation_count=None if shadow_risk is None else shadow_risk.observation_count,
            v61_shadow_probability=v61_shadow_p,
            v61_shadow_policy=POLICY_ID if v61_shadow_p is not None else None,
            volatility_analytic_probability=None if vol_estimate is None else vol_estimate.probability_above,
            volatility_expected_move_pct=None if vol_estimate is None else vol_estimate.expected_move_pct,
            volatility_weight=None if vol_estimate is None else overlay.weight,
            model_version=self.bundle.model_version,
        )


class PredictionJsonlWriter:
    def __init__(self, bootstrap_root: Path) -> None:
        root = bootstrap_root.resolve()
        if root.name == "raw" and root.parent.name == "data":
            raise ValueError("live predictions cannot target canonical Phase 1 data/raw")
        self.root = root

    def append(self, record: LivePredictionRecord) -> Path:
        day = datetime.fromtimestamp(record.prediction_ts_ns / NS, tz=timezone.utc).date().isoformat()
        path = self.root / "predictions" / day / "predictions.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        encoded = json.dumps(record.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(encoded + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        return path


def persist_prediction_tick(
    market: LiveMarket | None,
    prediction: LivePredictionRecord,
    *,
    now_ns: int,
    final_gate: FinalForecastGate,
    final_writer: FinalForecastWriter,
    prediction_writer: PredictionJsonlWriter,
):
    """Persist the deadline-sensitive immutable decision BEFORE the 1 Hz archive.

    The continuous prediction JSONL is useful for diagnostics, but each append
    flushes and fsyncs. It must not sit on the critical path before the 240s
    decision lock. Only the existing fail-closed gate decides the forecast.
    """
    final = final_gate.evaluate(market, now_ns=now_ns, prediction=prediction)
    saved_path = None
    if final is not None and market is not None:
        saved_path = final_writer.save(
            final, market_close_ts_ns=market.close_ts_ns,
        )
    prediction_writer.append(prediction)
    return final, saved_path


async def _run_live_async(collector: CollectorSettings, bootstrap: BootstrapSettings) -> None:
    from .frozen_specialist_480 import FILENAME, load_frozen_specialist
    from .shadow_live_480 import Shadow480Writer, capture_research_shadow
    from .forward_feature_evidence_480 import Forward480FeatureWriter, capture_forward_480_feature
    from .settlement_challenger_480 import SettlementShadowWriter, capture_settlement_shadow
    from .adaptive_ensemble_480 import AdaptiveEnsembleWriter, capture_adaptive_ensemble
    from .momentum_capture import MomentumRecorder

    bundle, pipeline = load_default_model(bootstrap.bootstrap_dir)
    state = LiveFeatureState()
    predictor = LivePredictor(state=state, bundle=bundle, pipeline=pipeline, settings=bootstrap)
    writer = PredictionJsonlWriter(bootstrap.bootstrap_dir)
    final_gate = FinalForecastGate()
    final_writer = FinalForecastWriter(bootstrap.bootstrap_dir)
    forward_feature_writer = Forward480FeatureWriter(bootstrap.bootstrap_dir)
    # Unfitted causal settlement-window challenger: post-final research only.
    settlement_shadow_writer = SettlementShadowWriter(bootstrap.bootstrap_dir)
    adaptive_ensemble_writer = AdaptiveEnsembleWriter(bootstrap.bootstrap_dir)
    # This optional local research artifact is NEVER the promoted predictor.
    shadow_model = None
    shadow_writer = None
    shadow_freeze_path = bootstrap.bootstrap_dir.resolve() / FILENAME
    if shadow_freeze_path.is_file():
        try:
            shadow_model = load_frozen_specialist(shadow_freeze_path)
            shadow_writer = Shadow480Writer(bootstrap.bootstrap_dir)
            print(
                "READ-ONLY 480S SHADOW ENABLED: "
                f"frozen_sha={shadow_model['sha256']}", flush=True,
            )
        except (OSError, ValueError, TypeError) as exc:
            print(
                "READ-ONLY 480S SHADOW DISABLED: invalid frozen artifact "
                f"({type(exc).__name__})", flush=True,
            )
    # Optional V5 research model. Never load it as the production default.
    xgb_v5_model = None
    xgb_v5_path = bootstrap.bootstrap_dir.resolve() / "research/480_xgb_v5/frozen.json"
    if xgb_v5_path.is_file():
        try:
            from .xgb_v5 import load_frozen
            xgb_v5_model = load_frozen(xgb_v5_path)
            print(f"READ-ONLY XGB V5 SHADOW ENABLED: {xgb_v5_model.metadata['sha256']}", flush=True)
        except Exception as exc:
            print(f"READ-ONLY XGB V5 SHADOW DISABLED: {type(exc).__name__}", flush=True)
    kalshi = KalshiLiveFeed(collector, series_ticker=bootstrap.series_ticker)
    binance = BinanceLiveFeed(bootstrap.binance_symbol)

    async def on_kalshi(event: object) -> None:
        if isinstance(event, LiveMarket):
            state.update_market(event)
        elif isinstance(event, BRTIObservation):
            state.update_brti(event)
        elif isinstance(event, (LiveQuote, LiveTrade, MarketLifecycle)):
            state.update_kalshi(event)

    async def on_binance(bar: BinanceBar) -> None:
        state.update_binance(bar)

    async def predict_loop() -> None:
        while True:
            now_ns = time.time_ns()
            # One causal prediction per tick feeds both continuous diagnostics
            # and the independent single-shot 240s final-forecast gate.
            market = state.market
            prediction = predictor.predict(now_ns)
            final, saved_path = persist_prediction_tick(
                market, prediction, now_ns=now_ns, final_gate=final_gate,
                final_writer=final_writer, prediction_writer=writer,
            )
            if saved_path is not None:
                print(
                        f"FINAL FORECAST: {final.market_ticker} "
                        f"{final.forecast} confidence={final.confidence} "
                        f"remaining={final.seconds_remaining:.3f}s "
                        f"reason={final.reason or 'OK'} "
                        f"file={saved_path}",
                        flush=True,
                    )
            # One future 480s shadow per saved final, AFTER the authoritative
            # final and continuous diagnosis are persisted. Errors cannot
            # change an incumbent decision or reach AutoTrade.
            if saved_path is not None and shadow_model is not None and shadow_writer is not None:
                try:
                    shadow_path = capture_research_shadow(
                        frozen=shadow_model, final=final, prediction=prediction,
                        state=state, writer=shadow_writer,
                    )
                    if shadow_path is not None:
                        print(f"RESEARCH 480S SHADOW: {shadow_path}", flush=True)
                except Exception as exc:
                    print(
                        f"RESEARCH 480S SHADOW FAILED: {type(exc).__name__}",
                        flush=True,
                    )
            # Settlement-native 60-second BRTI-average research shadow.
            # Run ONLY after the immutable final decision has been saved.
            # Unavailable causal BRTI inputs become an explicit unavailable
            # record; any exception remains isolated from predictions/orders.
            if saved_path is not None:
                try:
                    settlement_shadow_path = capture_settlement_shadow(
                        final=final, prediction=prediction,
                        final_file=saved_path, writer=settlement_shadow_writer,
                    )
                    if settlement_shadow_path is not None:
                        print(
                            f"RESEARCH SETTLEMENT SHADOW: {settlement_shadow_path}",
                            flush=True,
                        )
                except Exception as exc:
                    print(
                        f"RESEARCH SETTLEMENT SHADOW FAILED: {type(exc).__name__}",
                        flush=True,
                    )
            # Adapt only to independently fetched PRIOR settlements; this
            # hash-bound ensemble is a nontrading, post-challenger research output.
            # Never permit research errors to block live forecasts or orders.
            if saved_path is not None:
                try:
                    ensemble_path = capture_adaptive_ensemble(
                        root=bootstrap.bootstrap_dir,
                        final=final, writer=adaptive_ensemble_writer,
                    )
                    if ensemble_path is not None:
                        print(
                            f"RESEARCH ADAPTIVE ENSEMBLE: {ensemble_path}",
                            flush=True,
                        )
                except Exception as exc:
                    print(
                        f"RESEARCH ADAPTIVE ENSEMBLE FAILED: {type(exc).__name__}",
                        flush=True,
                    )
            # Append immutable, LABEL-FREE causal feature evidence only AFTER
            # the authoritative final decision is saved. A failure cannot
            # change the final decision, live model or any AutoTrade outcome.
            if saved_path is not None:
                try:
                    captured = capture_forward_480_feature(
                        state=state, prediction=prediction, final=final,
                        forecast_file=saved_path, writer=forward_feature_writer,
                    )
                    if captured is not None:
                        print(f"RESEARCH 480S FEATURE SNAPSHOT: {captured}", flush=True)
                except Exception as exc:
                    print(
                        f"RESEARCH 480S FEATURE SNAPSHOT FAILED: {type(exc).__name__}",
                        flush=True,
                    )
            # The incumbent and its causal snapshot have already been persisted.
            # Never consult challenger output on the decision or trading path.
            if saved_path is not None and xgb_v5_model is not None:
                try:
                    from .xgb_v5 import capture
                    xgb_path = await asyncio.to_thread(
                        capture, bootstrap.bootstrap_dir, xgb_v5_model, final,
                    )
                    if xgb_path is not None:
                        print(f"RESEARCH XGB V5 SHADOW: {xgb_path}", flush=True)
                except Exception as exc:
                    print(f"RESEARCH XGB V5 SHADOW FAILED: {type(exc).__name__}", flush=True)
            sleep_seconds = max(0.001, 1.0 - ((time.time_ns() - now_ns) / NS))
            await asyncio.sleep(sleep_seconds)

    momentum_recorder = MomentumRecorder(bootstrap.bootstrap_dir)
    print(f"MOMENTUM CAPTURE: {momentum_recorder.path}", flush=True)
    tasks = [
        asyncio.create_task(kalshi.run_forever(on_kalshi, observer=momentum_recorder), name="bootstrap-kalshi-live"),
        asyncio.create_task(binance.run_forever(on_binance), name="bootstrap-binance-live"),
        asyncio.create_task(predict_loop(), name="bootstrap-prediction-loop"),
    ]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.to_thread(momentum_recorder.close)


def run_live() -> int:
    """Run the isolated predictor forever; this entrypoint has no trading side effects."""
    asyncio.run(_run_live_async(CollectorSettings(), BootstrapSettings()))
    return 0