from __future__ import annotations

"""Independent read-only Kalshi market/BRTI feed for bootstrap live inference."""

import asyncio
import inspect
import json
import logging
import math
import time
from collections.abc import Callable
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import websockets
from pydantic import BaseModel, ConfigDict, Field

from ..auth import create_auth_headers, load_private_key, load_private_key_pem
from ..trading.vault import CredentialVault, VaultError
from ..config import CollectorSettings
from ..discovery import fetch_open_events_payload


NS = 1_000_000_000
LOGGER = logging.getLogger(__name__)


class LiveFeedProtocolError(RuntimeError):
    """Raised when a required Kalshi live datum is malformed or ambiguous."""


class LiveMarket(BaseModel):
    model_config = ConfigDict(frozen=True)

    ticker: str
    strike: float = Field(gt=0)
    open_ts_ns: int = Field(gt=0)
    close_ts_ns: int = Field(gt=0)
    open_interest: float = Field(default=0.0, ge=0)


class LiveQuote(BaseModel):
    model_config = ConfigDict(frozen=True)

    market_ticker: str
    # For order-book snapshots/deltas this is the LOCAL availability time:
    # Kalshi's snapshot lacks a matching event timestamp and subsequent deltas
    # can carry earlier exchange event times despite increasing sequence numbers.
    source_ts_ns: int = Field(gt=0)
    yes_bid: float | None = Field(default=None, ge=0.0, le=1.0)
    yes_ask: float | None = Field(default=None, ge=0.0, le=1.0)
    # Kalshi's YES and NO book levels are the two sides of one YES quote.
    # Preserve best-level queue size without inventing deeper-book liquidity.
    yes_bid_depth: float | None = Field(default=None, ge=0.0)
    yes_ask_depth: float | None = Field(default=None, ge=0.0)
    exchange_ts_ns: int | None = Field(default=None, gt=0)


class LiveTrade(BaseModel):
    model_config = ConfigDict(frozen=True)

    market_ticker: str
    source_ts_ns: int = Field(gt=0)
    yes_price: float = Field(ge=0.0, le=1.0)
    count: float = Field(ge=0.0)
    taker_side: str


class BRTIObservation(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_ts_ns: int = Field(gt=0)
    value: float = Field(gt=0)
    # Exchange-published trailing average, display only; never substitute for raw ticks.
    trailing_average: float | None = Field(default=None, gt=0, allow_inf_nan=False)


class MarketLifecycle(BaseModel):
    model_config = ConfigDict(frozen=True)

    market_ticker: str
    event_type: str
    receive_ts_ns: int = Field(gt=0)
    floor_strike: float | None = Field(default=None, gt=0)


def _finite_float(value: object, field: str, *, minimum: float | None = None) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise LiveFeedProtocolError(f"invalid Kalshi {field}") from exc
    if not math.isfinite(result):
        raise LiveFeedProtocolError(f"invalid Kalshi {field}")
    if minimum is not None and result < minimum:
        raise LiveFeedProtocolError(f"invalid Kalshi {field}")
    return result


def _book_decimal(value: object, field: str, *, minimum: Decimal | None = None, maximum: Decimal | None = None) -> Decimal:
    """Parse wire-format fixed-point values without binary floating-point drift."""
    if isinstance(value, bool) or value is None:
        raise LiveFeedProtocolError(f"invalid Kalshi {field}")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise LiveFeedProtocolError(f"invalid Kalshi {field}") from exc
    if not result.is_finite() or (minimum is not None and result < minimum) or (maximum is not None and result > maximum):
        raise LiveFeedProtocolError(f"invalid Kalshi {field}")
    return result


def _book_snapshot_levels(rows: object, field: str) -> dict[Decimal, Decimal]:
    """Validate a whole fixed-point snapshot before replacing live book state."""
    if not isinstance(rows, list):
        raise LiveFeedProtocolError(f"malformed Kalshi {field} orderbook snapshot")
    levels: dict[Decimal, Decimal] = {}
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            raise LiveFeedProtocolError(f"malformed Kalshi {field} orderbook level")
        price = _book_decimal(row[0], "orderbook price", minimum=Decimal(0), maximum=Decimal(1))
        quantity = _book_decimal(row[1], "orderbook quantity", minimum=Decimal(0))
        if price in levels:
            raise LiveFeedProtocolError(f"duplicate Kalshi {field} orderbook price")
        if quantity > 0:
            levels[price] = quantity
    return levels


def _epoch_to_ns(value: int) -> int:
    if 1_000_000_000_000 <= value < 100_000_000_000_000:
        return value * 1_000_000
    if 100_000_000_000_000 <= value < 100_000_000_000_000_000:
        return value * 1_000
    if 100_000_000_000_000_000 <= value < 100_000_000_000_000_000_000:
        return value
    if 1_000_000_000 <= value < 10_000_000_000:
        return value * NS
    raise LiveFeedProtocolError("unsupported Kalshi timestamp magnitude")


def _time_to_ns(value: object, field: str) -> int:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return _epoch_to_ns(int(value))
        except (TypeError, ValueError) as exc:
            raise LiveFeedProtocolError(f"invalid Kalshi {field}") from exc
    if not isinstance(value, str) or not value.strip():
        raise LiveFeedProtocolError(f"invalid Kalshi {field}")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise LiveFeedProtocolError(f"invalid Kalshi {field}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp() * NS)


def _message_ts_ns(msg: dict, receive_ts_ns: int) -> int:
    if msg.get("ts_ms") is not None:
        return _epoch_to_ns(int(msg["ts_ms"]))
    if msg.get("ts") is not None:
        raw = msg["ts"]
        if isinstance(raw, str) and not raw.strip().isdigit():
            return _time_to_ns(raw, "message timestamp")
        return _epoch_to_ns(int(raw))
    return receive_ts_ns


async def _dispatch(callback: Callable[[object], object], event: object) -> None:
    result = callback(event)
    if inspect.isawaitable(result):
        await result


def _needs_market_refresh(event: MarketLifecycle, market: LiveMarket | None, series_ticker: str) -> bool:
    """A series-wide lifecycle update must not restart an unrelated market feed.

    When no market is active, newly activated series markets prompt discovery.
    The current market is also refreshed at its scheduled close in run_forever.
    """
    if market is None:
        return event.event_type == "activated" and event.market_ticker.startswith(f"{series_ticker}-")
    return event.market_ticker == market.ticker and event.event_type in {
        "created",
        "activated",
        "deactivated",
        "close_date_updated",
        "determined",
        "settled",
        "metadata_updated",
    }


def resolve_live_credentials(
    settings: CollectorSettings, *, vault: CredentialVault | None = None
):
    """Use the main website's saved key first, then legacy KALSHI_ .env.

    This keeps live read-only market data working after API-key rotation without
    duplicating credentials in .env. A corrupt saved vault fails closed: it must
    never silently fall back to a revoked or unintended key.
    """
    if vault is None:
        try:
            vault = CredentialVault()
        except VaultError:
            # Non-Windows / no DPAPI: preserve the original .env path.
            vault = None
    if vault is not None and vault.exists():
        key_id, pem = vault.load()
        key = load_private_key_pem(pem)
        return key_id, key

    key_id, private_key_path = settings.require_credentials()
    return key_id, load_private_key(private_key_path)


class KalshiLiveFeed:
    """Owns a separate authenticated market-data connection and in-memory book only."""

    def __init__(self, settings: CollectorSettings, *, series_ticker: str = "KXBTC15M") -> None:
        self.settings = settings
        self.series_ticker = series_ticker
        self._yes_levels: dict[str, dict[Decimal, Decimal]] = {}
        self._ask_levels: dict[str, dict[Decimal, Decimal]] = {}
        # Book ordering is defined by the subscription sequence, NOT msg.ts_ms.
        self._book_sequences: dict[int, int] = {}

    def subscription_messages(self, market_tickers: list[str]) -> list[dict]:
        messages: list[dict] = []
        next_id = 1
        tickers = sorted(set(market_tickers))
        if tickers:
            messages.append(
                {
                    "id": next_id,
                    "cmd": "subscribe",
                    "params": {
                        "channels": ["orderbook_delta"],
                        "market_tickers": tickers,
                        "use_yes_price": True,
                    },
                }
            )
            messages.append(
                {
                    "id": next_id + 1,
                    "cmd": "subscribe",
                    "params": {"channels": ["trade"], "market_tickers": tickers},
                }
            )
            next_id += 2
        messages.extend(
            [
                {
                    "id": next_id,
                    "cmd": "subscribe",
                    "params": {"channels": ["cfbenchmarks_value"], "index_ids": ["BRTI"]},
                },
                {
                    "id": next_id + 1,
                    "cmd": "subscribe",
                    "params": {"channels": ["market_lifecycle_v2"]},
                },
            ]
        )
        return messages

    def market_from_events_payload(self, payload: dict, *, now_ns: int | None = None) -> LiveMarket | None:
        """Select a readable active round; optionally exclude already-closed rounds."""
        candidates: list[LiveMarket] = []
        for event in payload.get("events", []):
            if not isinstance(event, dict) or event.get("series_ticker") != self.series_ticker:
                continue
            for raw in event.get("markets", []):
                if not isinstance(raw, dict) or raw.get("status") != "active" or not raw.get("ticker"):
                    continue
                strike_raw = raw.get("floor_strike")
                if strike_raw is None:
                    strike_raw = raw.get("floor_strike_dollars")
                if strike_raw is None:
                    strike_raw = raw.get("strike")
                if strike_raw is None:
                    continue
                try:
                    strike = _finite_float(strike_raw, "market strike", minimum=0.0)
                    if strike <= 0.0:
                        continue
                    open_ts_ns = _time_to_ns(raw.get("open_time") or raw.get("open_ts"), "market open time")
                    close_ts_ns = _time_to_ns(raw.get("close_time") or raw.get("close_ts"), "market close time")
                    if close_ts_ns <= open_ts_ns:
                        continue
                    if now_ns is not None and close_ts_ns <= now_ns:
                        continue
                    oi_raw = raw.get("open_interest_fp", raw.get("open_interest", 0.0))
                    open_interest = _finite_float(oi_raw or 0.0, "open interest", minimum=0.0)
                except LiveFeedProtocolError:
                    continue
                candidates.append(
                    LiveMarket(
                        ticker=str(raw["ticker"]),
                        strike=strike,
                        open_ts_ns=open_ts_ns,
                        close_ts_ns=close_ts_ns,
                        open_interest=open_interest,
                    )
                )
        if not candidates:
            return None
        return min(candidates, key=lambda market: (market.close_ts_ns, market.ticker))

    def _quote(self, ticker: str, receive_ts_ns: int, *, exchange_ts_ns: int | None = None) -> LiveQuote:
        yes = self._yes_levels.get(ticker, {})
        asks = self._ask_levels.get(ticker, {})
        return LiveQuote(
            market_ticker=ticker,
            source_ts_ns=receive_ts_ns,
            yes_bid=float(max(yes)) if yes else None,
            yes_ask=float(min(asks)) if asks else None,
            yes_bid_depth=float(yes[max(yes)]) if yes else None,
            yes_ask_depth=float(asks[min(asks)]) if asks else None,
            exchange_ts_ns=exchange_ts_ns,
        )

    @staticmethod
    def _exchange_ts_ns(payload: dict, msg: dict) -> int | None:
        # Diagnostic provenance only; NEVER use exchange event time to order
        # successive observed book states or claim information was known early.
        if msg.get("ts_ms") is not None or msg.get("ts") is not None:
            return _message_ts_ns(msg, 0)
        if payload.get("sending_ts_ms") is not None:
            return _epoch_to_ns(int(payload["sending_ts_ms"]))
        return None

    def _check_book_sequence(self, payload: dict, kind: str) -> tuple[int, int] | None:
        sid, seq = payload.get("sid"), payload.get("seq")
        if sid is None and seq is None:
            # Allows manually constructed unit-test fixtures. run_forever
            # enforces both fields for actual WebSocket book messages.
            return None
        if (
            not isinstance(sid, int) or isinstance(sid, bool) or sid < 0
            or not isinstance(seq, int) or isinstance(seq, bool) or seq < 0
        ):
            raise LiveFeedProtocolError("invalid orderbook subscription sequence")
        previous = self._book_sequences.get(sid)
        if kind == "orderbook_delta":
            if previous is None:
                raise LiveFeedProtocolError("orderbook delta received before sequenced snapshot")
            if seq != previous + 1:
                raise LiveFeedProtocolError(
                    f"orderbook sequence discontinuity: sid={sid}, expected={previous + 1}, received={seq}"
                )
        elif previous is not None and seq <= previous:
            raise LiveFeedProtocolError("out-of-order orderbook snapshot sequence")
        return sid, seq

    def process_message(self, payload: dict, *, receive_ts_ns: int) -> tuple[object, ...]:
        if not isinstance(payload, dict):
            raise LiveFeedProtocolError("Kalshi WebSocket payload must be an object")
        kind = str(payload.get("type", ""))
        msg = payload.get("msg")
        if not isinstance(msg, dict):
            if kind in {"subscribed", "ok"}:
                return ()
            raise LiveFeedProtocolError("Kalshi message payload is missing")

        if kind == "orderbook_snapshot":
            sequence = self._check_book_sequence(payload, kind)
            ticker = str(msg.get("market_ticker", ""))
            if not ticker:
                raise LiveFeedProtocolError("orderbook snapshot lacks ticker")
            # Kalshi sends fixed-point decimal strings for prices and quantities.
            # Converting each delta to float accumulates roundoff and produces
            # false negative quantities after many matched add/remove operations.
            yes = _book_snapshot_levels(msg.get("yes_dollars_fp", []), "YES")
            asks = _book_snapshot_levels(msg.get("no_dollars_fp", []), "NO")
            self._yes_levels[ticker] = yes
            self._ask_levels[ticker] = asks
            if sequence is not None:
                self._book_sequences[sequence[0]] = sequence[1]
            return (self._quote(
                ticker, receive_ts_ns, exchange_ts_ns=self._exchange_ts_ns(payload, msg)
            ),)

        if kind == "orderbook_delta":
            sequence = self._check_book_sequence(payload, kind)
            ticker = str(msg.get("market_ticker", ""))
            side = str(msg.get("side", ""))
            if not ticker or side not in {"yes", "no"}:
                raise LiveFeedProtocolError("malformed orderbook delta")
            price = _book_decimal(msg.get("price_dollars"), "orderbook price", minimum=Decimal(0), maximum=Decimal(1))
            delta = _book_decimal(msg.get("delta_fp"), "orderbook delta")
            ladder = self._yes_levels.setdefault(ticker, {}) if side == "yes" else self._ask_levels.setdefault(ticker, {})
            new_quantity = ladder.get(price, Decimal(0)) + delta
            if new_quantity < 0:
                # Fail closed on genuinely inconsistent exchange updates.
                # With exact decimal arithmetic, this cannot be float noise.
                raise LiveFeedProtocolError("orderbook delta would create negative quantity")
            if new_quantity == 0:
                ladder.pop(price, None)
            else:
                ladder[price] = new_quantity
            if sequence is not None:
                self._book_sequences[sequence[0]] = sequence[1]
            return (self._quote(
                ticker, receive_ts_ns, exchange_ts_ns=self._exchange_ts_ns(payload, msg)
            ),)

        if kind == "trade":
            ticker = str(msg.get("market_ticker", ""))
            if not ticker:
                raise LiveFeedProtocolError("trade lacks market ticker")
            price = _finite_float(msg.get("yes_price_dollars"), "trade yes price")
            count = _finite_float(msg.get("count_fp"), "trade count", minimum=0.0)
            side = str(msg.get("taker_outcome_side") or msg.get("taker_side") or "")
            if not 0.0 <= price <= 1.0 or side not in {"yes", "no"}:
                raise LiveFeedProtocolError("malformed trade direction/price")
            return (
                LiveTrade(
                    market_ticker=ticker,
                    source_ts_ns=_message_ts_ns(msg, receive_ts_ns),
                    yes_price=price,
                    count=count,
                    taker_side=side,
                ),
            )

        if kind == "cfbenchmarks_value":
            if str(msg.get("index_id", "")) != "BRTI":
                return ()
            raw_data = msg.get("data")
            if isinstance(raw_data, str):
                try:
                    data = json.loads(raw_data)
                except json.JSONDecodeError as exc:
                    raise LiveFeedProtocolError("malformed BRTI payload") from exc
            elif isinstance(raw_data, dict):
                data = raw_data
            else:
                raise LiveFeedProtocolError("BRTI data payload is missing")
            if not isinstance(data, dict):
                raise LiveFeedProtocolError("BRTI data payload is not an object")
            value_raw = next((data[key] for key in ("value", "price", "rate", "index_value") if data.get(key) is not None), None)
            time_raw = data.get("time") or data.get("ts_ms") or data.get("timestamp")
            if value_raw is None or time_raw is None:
                raise LiveFeedProtocolError("BRTI value/timestamp is missing")
            value = _finite_float(value_raw, "BRTI value", minimum=0.0)
            if value <= 0.0:
                raise LiveFeedProtocolError("BRTI value must be positive")
            source_ts_ns = _epoch_to_ns(int(time_raw))
            average = None
            window = msg.get("avg_60s_data")
            if isinstance(window, dict):
                # Official 1Hz channel: preceding 60 seconds, excluding current tick.
                # Do not mistake a short warm-up or the final-minute accumulator
                # for a full trailing average. Invalid optional metadata must not
                # affect the raw settlement observations or trained predictor.
                try:
                    count = window.get("window_size")
                    start = window.get("window_start_ts_ms")
                    end = window.get("window_end_ts_exclusive")
                    if (
                        type(count) is int and 59 <= count <= 61
                        and type(start) is int and type(end) is int
                        and end * 1_000_000 == source_ts_ns and end - start == 60_000
                    ):
                        parsed = _finite_float(window.get("value"), "BRTI trailing average")
                        if parsed > 0:
                            average = parsed
                except (LiveFeedProtocolError, ValueError, TypeError, OverflowError):
                    pass
            return (BRTIObservation(source_ts_ns=source_ts_ns, value=value, trailing_average=average),)

        if kind == "market_lifecycle_v2":
            ticker = str(msg.get("market_ticker", ""))
            event_type = str(msg.get("event_type", ""))
            if not ticker or not event_type:
                raise LiveFeedProtocolError("malformed market lifecycle event")
            floor = msg.get("floor_strike")
            floor_strike = None if floor is None else _finite_float(floor, "lifecycle strike", minimum=0.0)
            if floor_strike is not None and floor_strike <= 0.0:
                raise LiveFeedProtocolError("lifecycle strike must be positive")
            return (
                MarketLifecycle(
                    market_ticker=ticker,
                    event_type=event_type,
                    receive_ts_ns=receive_ts_ns,
                    floor_strike=floor_strike,
                ),
            )

        if kind in {"subscribed", "ok", "unsubscribed"}:
            return ()
        if kind == "error":
            raise LiveFeedProtocolError(f"Kalshi subscription error: {msg.get('msg') or msg.get('code')}")
        return ()

    async def run_forever(self, callback: Callable[[object], object], *, observer=None) -> None:
        delay = self.settings.reconnect_initial_seconds
        while True:
            try:
                events_payload = await fetch_open_events_payload(
                    base_url=self.settings.rest_base_url,
                    series_ticker=self.series_ticker,
                )
                market = self.market_from_events_payload(events_payload, now_ns=time.time_ns())
                if market is None:
                    # An empty book subscription cannot turn into a populated
                    # market without another discovery pass. The websocket's
                    # lifecycle channel may not emit "activated" while connected,
                    # particularly if a round activated before subscription.
                    # Re-query REST on a bounded cadence instead of idling forever.
                    LOGGER.info(
                        "No active, readable %s market; retrying discovery in 5 seconds",
                        self.series_ticker,
                    )
                    await asyncio.sleep(5.0)
                    delay = self.settings.reconnect_initial_seconds
                    continue
                tickers = [market.ticker]
                await _dispatch(callback, market)

                key_id, private_key = resolve_live_credentials(self.settings)
                headers = create_auth_headers(
                    key_id=key_id,
                    private_key=private_key,
                    method="GET",
                    path="/trade-api/ws/v2",
                )
                # A reconnect must never reuse the previous connection's orderbook.
                self._yes_levels.clear()
                self._ask_levels.clear()
                self._book_sequences.clear()
                async with websockets.connect(
                    self.settings.ws_url,
                    additional_headers=headers,
                    ping_interval=20,
                    ping_timeout=20,
                    max_queue=4096,
                ) as ws:
                    if observer is not None:
                        observer.begin(market)
                    for message in self.subscription_messages(tickers):
                        await ws.send(json.dumps(message, separators=(",", ":")))
                    delay = self.settings.reconnect_initial_seconds
                    while True:
                        # Scheduled market close is a separate mandatory rollover
                        # trigger, even if its lifecycle event is lost.
                        if market is not None and time.time_ns() >= market.close_ts_ns:
                            raise LiveFeedProtocolError("tracked market has closed; refreshing active market")
                        raw = await asyncio.wait_for(ws.recv(), timeout=self.settings.stale_after_seconds)
                        receive_ts_ns = time.time_ns()
                        try:
                            payload = json.loads(raw)
                        except (json.JSONDecodeError, TypeError) as exc:
                            raise LiveFeedProtocolError("malformed Kalshi WebSocket frame") from exc
                        if payload.get("type") in {"orderbook_snapshot", "orderbook_delta"}:
                            if payload.get("sid") is None or payload.get("seq") is None:
                                raise LiveFeedProtocolError("live orderbook frame missing subscription sequence")
                        events = self.process_message(payload, receive_ts_ns=receive_ts_ns)
                        if observer is not None:
                            observer.frame(payload, events, receive_ts_ns)
                        for event in events:
                            await _dispatch(callback, event)
                            if isinstance(event, MarketLifecycle) and _needs_market_refresh(
                                event, market, self.series_ticker
                            ):
                                raise LiveFeedProtocolError("tracked market lifecycle changed; refreshing live market")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                LOGGER.warning(
                    "Kalshi live feed restarting (%s): %s; reconnect delay %.2fs",
                    type(exc).__name__, exc, delay,
                )
                await asyncio.sleep(delay)
                delay = min(delay * 2.0, self.settings.reconnect_max_seconds)
            finally:
                if observer is not None:
                    observer.end()
