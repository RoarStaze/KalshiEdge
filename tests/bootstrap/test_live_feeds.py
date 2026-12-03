from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest

from kalshi_edge.config import CollectorSettings


def test_kalshi_live_feed_has_no_collector_writer_or_order_surface() -> None:
    from kalshi_edge.bootstrap import live_kalshi

    source = inspect.getsource(live_kalshi)
    assert "RawSegmentWriter" not in source
    assert "KalshiCollector" not in source

    feed = live_kalshi.KalshiLiveFeed(
        CollectorSettings(key_id="test-key", private_key_path=Path("test.pem")),
        series_ticker="KXBTC15M",
    )
    forbidden = ("order", "cancel", "portfolio", "position", "fill")
    public_names = [name.lower() for name in dir(feed) if not name.startswith("_")]
    assert not [name for name in public_names if any(token in name for token in forbidden)]


def test_kalshi_subscriptions_use_unified_yes_price_and_read_only_channels() -> None:
    from kalshi_edge.bootstrap.live_kalshi import KalshiLiveFeed

    feed = KalshiLiveFeed(
        CollectorSettings(key_id="test-key", private_key_path=Path("test.pem")),
        series_ticker="KXBTC15M",
    )
    messages = feed.subscription_messages(["KXBTC15M-TEST"])

    orderbook = next(message for message in messages if message["params"]["channels"] == ["orderbook_delta"])
    assert orderbook["params"]["market_tickers"] == ["KXBTC15M-TEST"]
    assert orderbook["params"]["use_yes_price"] is True
    channels = {message["params"]["channels"][0] for message in messages}
    assert channels == {"orderbook_delta", "trade", "cfbenchmarks_value", "market_lifecycle_v2"}


def test_kalshi_feed_parses_market_quote_trade_brti_and_lifecycle() -> None:
    from kalshi_edge.bootstrap.live_kalshi import (
        BRTIObservation,
        KalshiLiveFeed,
        LiveMarket,
        LiveQuote,
        LiveTrade,
        MarketLifecycle,
    )

    feed = KalshiLiveFeed(
        CollectorSettings(key_id="test-key", private_key_path=Path("test.pem")),
        series_ticker="KXBTC15M",
    )

    market = feed.market_from_events_payload(
        {
            "events": [
                {
                    "series_ticker": "KXBTC15M",
                    "markets": [
                        {
                            "ticker": "KXBTC15M-TEST",
                            "status": "active",
                            "floor_strike": 60000.0,
                            "open_time": "2026-08-31T19:00:00Z",
                            "close_time": "2026-08-31T19:15:00Z",
                            "open_interest_fp": "12.50",
                        }
                    ],
                }
            ]
        }
    )
    assert isinstance(market, LiveMarket)
    assert market.ticker == "KXBTC15M-TEST"
    assert market.strike == 60000.0
    assert market.close_ts_ns > market.open_ts_ns

    snapshot = feed.process_message(
        {
            "type": "orderbook_snapshot",
            "msg": {
                "market_ticker": "KXBTC15M-TEST",
                "yes_dollars_fp": [["0.4100", "10.00"]],
                "no_dollars_fp": [["0.5900", "8.00"]],
            },
        },
        receive_ts_ns=1_800_000_000_000_000_000,
    )
    assert len(snapshot) == 1
    assert isinstance(snapshot[0], LiveQuote)
    assert snapshot[0].yes_bid == 0.41
    assert snapshot[0].yes_ask == 0.59

    delta = feed.process_message(
        {
            "type": "orderbook_delta",
            "msg": {
                "market_ticker": "KXBTC15M-TEST",
                "side": "no",
                "price_dollars": "0.5700",
                "delta_fp": "3.00",
                "ts_ms": 1_800_000_000_100,
            },
        },
        receive_ts_ns=1_800_000_000_200_000_000,
    )
    assert isinstance(delta[0], LiveQuote)
    assert delta[0].yes_ask == 0.57

    trade = feed.process_message(
        {
            "type": "trade",
            "msg": {
                "market_ticker": "KXBTC15M-TEST",
                "yes_price_dollars": "0.5800",
                "count_fp": "2.50",
                "taker_outcome_side": "yes",
                "ts_ms": 1_800_000_001_000,
            },
        },
        receive_ts_ns=1_800_000_001_100_000_000,
    )
    assert isinstance(trade[0], LiveTrade)
    assert trade[0].yes_price == 0.58
    assert trade[0].count == 2.5
    assert trade[0].taker_side == "yes"

    brti = feed.process_message(
        {
            "type": "cfbenchmarks_value",
            "msg": {
                "index_id": "BRTI",
                "data": json.dumps({"time": 1_800_000_002_000, "value": "60001.25"}),
            },
        },
        receive_ts_ns=1_800_000_002_100_000_000,
    )
    assert isinstance(brti[0], BRTIObservation)
    assert brti[0].value == 60001.25
    assert brti[0].source_ts_ns == 1_800_000_002_000_000_000

    lifecycle = feed.process_message(
        {
            "type": "market_lifecycle_v2",
            "msg": {
                "market_ticker": "KXBTC15M-TEST",
                "event_type": "metadata_updated",
                "floor_strike": 60005.0,
            },
        },
        receive_ts_ns=1_800_000_003_000_000_000,
    )
    assert isinstance(lifecycle[0], MarketLifecycle)
    assert lifecycle[0].event_type == "metadata_updated"
    assert lifecycle[0].floor_strike == 60005.0




def test_orderbook_quote_observation_time_is_monotonic_despite_older_exchange_timestamps() -> None:
    """A snapshot has no event ts; sequenced deltas can have earlier event times."""
    from kalshi_edge.bootstrap.live import LiveFeatureState
    from kalshi_edge.bootstrap.live_kalshi import (
        KalshiLiveFeed, LiveMarket,
    )

    feed = KalshiLiveFeed(
        CollectorSettings(key_id="test-key", private_key_path=Path("test.pem")),
    )
    state = LiveFeatureState()
    ticker = "KXBTC15M-TIMESTAMP"
    state.update_market(LiveMarket(
        ticker=ticker, strike=60000.0,
        open_ts_ns=1_800_000_000_000_000_000,
        close_ts_ns=1_800_000_900_000_000_000,
    ))
    received_snapshot = 1_800_000_000_500_000_000
    snapshot = feed.process_message({
        "type": "orderbook_snapshot", "sid": 1, "seq": 41,
        "sending_ts_ms": 1_800_000_000_400,
        "msg": {
            "market_ticker": ticker,
            "yes_dollars_fp": [["0.41", "2.00"]],
            "no_dollars_fp": [["0.59", "3.00"]],
        },
    }, receive_ts_ns=received_snapshot)[0]
    state.update_kalshi(snapshot)
    assert snapshot.source_ts_ns == received_snapshot
    assert snapshot.exchange_ts_ns == 1_800_000_000_400_000_000

    # Exchange ts_ms precedes even the snapshot's send time, as is
    # explicitly possible in Kalshi's documented message examples.
    first = feed.process_message({
        "type": "orderbook_delta", "sid": 1, "seq": 42,
        "msg": {
            "market_ticker": ticker, "side": "yes",
            "price_dollars": "0.41", "delta_fp": "1.00",
            "ts_ms": 1_800_000_000_100,
        },
    }, receive_ts_ns=received_snapshot + 100_000_000)[0]
    state.update_kalshi(first)
    assert first.exchange_ts_ns < snapshot.exchange_ts_ns
    assert first.source_ts_ns > snapshot.source_ts_ns
    assert state.invalid_reason is None

    # A subsequent exchange event timestamp may also go backwards; a
    # continuous sequence establishes the causal book update order.
    second = feed.process_message({
        "type": "orderbook_delta", "sid": 1, "seq": 43,
        "msg": {
            "market_ticker": ticker, "side": "yes",
            "price_dollars": "0.41", "delta_fp": "-1.00",
            "ts_ms": 1_800_000_000_050,
        },
    }, receive_ts_ns=received_snapshot + 200_000_000)[0]
    state.update_kalshi(second)
    assert second.exchange_ts_ns < first.exchange_ts_ns
    assert state.invalid_reason is None
    assert state.latest_quote_ts_ns == second.source_ts_ns
    assert state.latest_quote.yes_bid == 0.41


def test_orderbook_sequence_gap_rejects_delta_without_mutating_then_recovers_on_snapshot() -> None:
    from decimal import Decimal
    from kalshi_edge.bootstrap.live_kalshi import KalshiLiveFeed, LiveFeedProtocolError

    feed = KalshiLiveFeed(
        CollectorSettings(key_id="test-key", private_key_path=Path("test.pem")),
    )
    ticker = "KXBTC15M-SEQUENCE"
    feed.process_message({
        "type": "orderbook_snapshot", "sid": 2, "seq": 10,
        "msg": {
            "market_ticker": ticker,
            "yes_dollars_fp": [["0.40", "5.00"]],
            "no_dollars_fp": [["0.60", "4.00"]],
        },
    }, receive_ts_ns=1_800_000_000_000_000_000)

    def delta(seq, count):
        return {
            "type": "orderbook_delta", "sid": 2, "seq": seq,
            "msg": {
                "market_ticker": ticker, "side": "yes",
                "price_dollars": "0.40", "delta_fp": count,
            },
        }

    with pytest.raises(LiveFeedProtocolError, match="sequence discontinuity"):
        feed.process_message(delta(12, "-2.00"), receive_ts_ns=1_800_000_000_100_000_000)
    assert feed._yes_levels[ticker][Decimal("0.40")] == Decimal("5.00")
    assert feed._book_sequences[2] == 10

    # A fresh authoritative snapshot can repair this subscription state.
    feed.process_message({
        "type": "orderbook_snapshot", "sid": 2, "seq": 15,
        "msg": {
            "market_ticker": ticker,
            "yes_dollars_fp": [["0.40", "4.00"]],
            "no_dollars_fp": [["0.60", "3.00"]],
        },
    }, receive_ts_ns=1_800_000_000_200_000_000)
    feed.process_message(delta(16, "-1.00"), receive_ts_ns=1_800_000_000_300_000_000)
    assert feed._yes_levels[ticker][Decimal("0.40")] == Decimal("3.00")
    with pytest.raises(LiveFeedProtocolError, match="sequence"):
        feed.process_message(delta(16, "-1.00"), receive_ts_ns=1_800_000_000_400_000_000)


def test_orderbook_sequence_rejects_delta_without_prior_snapshot() -> None:
    from kalshi_edge.bootstrap.live_kalshi import KalshiLiveFeed, LiveFeedProtocolError
    feed = KalshiLiveFeed(
        CollectorSettings(key_id="test-key", private_key_path=Path("test.pem")),
    )
    with pytest.raises(LiveFeedProtocolError, match="before sequenced snapshot"):
        feed.process_message({
            "type": "orderbook_delta", "sid": 1, "seq": 1,
            "msg": {
                "market_ticker": "KXBTC15M-NO-SNAPSHOT",
                "side": "yes", "price_dollars": "0.40", "delta_fp": "1.00",
            },
        }, receive_ts_ns=1_800_000_000_000_000_000)



def test_orderbook_fixed_point_repeated_additions_do_not_create_phantom_negative_levels() -> None:
    """Regression: float accumulation could underflow past the -1e-12 guard."""
    from decimal import Decimal

    from kalshi_edge.bootstrap.live_kalshi import KalshiLiveFeed

    feed = KalshiLiveFeed(
        CollectorSettings(key_id="test-key", private_key_path=Path("test.pem")),
        series_ticker="KXBTC15M",
    )
    ticker = "KXBTC15M-PRECISION"
    feed.process_message(
        {
            "type": "orderbook_snapshot",
            "msg": {
                "market_ticker": ticker,
                "yes_dollars_fp": [["0.4100", "1.00"]],
                "no_dollars_fp": [["0.5900", "1.00"]],
            },
        },
        receive_ts_ns=1_800_000_000_000_000_000,
    )

    for _ in range(2000):
        feed.process_message(
            {
                "type": "orderbook_delta",
                "msg": {
                    "market_ticker": ticker,
                    "side": "yes",
                    "price_dollars": "0.4100",
                    "delta_fp": "0.07",
                },
            },
            receive_ts_ns=1_800_000_000_000_000_001,
        )

    assert feed._yes_levels[ticker][Decimal("0.41")] == Decimal("141.00")
    after = feed.process_message(
        {
            "type": "orderbook_delta",
            "msg": {
                "market_ticker": ticker,
                "side": "yes",
                "price_dollars": "0.41",
                "delta_fp": "-141.00",
            },
        },
        receive_ts_ns=1_800_000_000_000_000_002,
    )
    assert feed._yes_levels[ticker] == {}
    assert after[0].yes_bid is None
    assert after[0].yes_ask == 0.59


def test_orderbook_rejects_material_negative_quantities_and_invalid_fixed_point_values() -> None:
    from kalshi_edge.bootstrap.live_kalshi import (
        KalshiLiveFeed, LiveFeedProtocolError,
    )
    feed = KalshiLiveFeed(
        CollectorSettings(key_id="test-key", private_key_path=Path("test.pem")),
        series_ticker="KXBTC15M",
    )
    ticker = "KXBTC15M-INVALID"
    feed.process_message(
        {
            "type": "orderbook_snapshot",
            "msg": {
                "market_ticker": ticker,
                "yes_dollars_fp": [["0.4100", "1.00"]],
                "no_dollars_fp": [["0.5900", "8.00"]],
            },
        },
        receive_ts_ns=1_800_000_000_000_000_000,
    )
    with pytest.raises(LiveFeedProtocolError, match="negative quantity"):
        feed.process_message(
            {
                "type": "orderbook_delta",
                "msg": {
                    "market_ticker": ticker,
                    "side": "yes",
                    "price_dollars": "0.41",
                    "delta_fp": "-1.01",
                },
            },
            receive_ts_ns=1_800_000_000_000_000_001,
        )
    assert feed._yes_levels[ticker]
    for invalid in ("nan", "inf", "not-a-number"):
        with pytest.raises(LiveFeedProtocolError, match="orderbook delta"):
            feed.process_message(
                {
                    "type": "orderbook_delta",
                    "msg": {
                        "market_ticker": ticker,
                        "side": "yes",
                        "price_dollars": "0.41",
                        "delta_fp": invalid,
                    },
                },
                receive_ts_ns=1_800_000_000_000_000_001,
            )
    with pytest.raises(LiveFeedProtocolError):
        feed.process_message(
            {
                "type": "orderbook_snapshot",
                "msg": {
                    "market_ticker": ticker,
                    "yes_dollars_fp": [["0.42", "-1.00"]],
                    "no_dollars_fp": [],
                },
            },
            receive_ts_ns=1_800_000_000_000_000_002,
        )
    # A rejected snapshot must not erase the last sound book.
    assert feed._yes_levels[ticker]



def test_kalshi_feed_rejects_ambiguous_or_malformed_required_values() -> None:
    from kalshi_edge.bootstrap.live_kalshi import LiveFeedProtocolError, KalshiLiveFeed

    feed = KalshiLiveFeed(
        CollectorSettings(key_id="test-key", private_key_path=Path("test.pem")),
        series_ticker="KXBTC15M",
    )
    with pytest.raises(LiveFeedProtocolError):
        feed.process_message(
            {
                "type": "trade",
                "msg": {
                    "market_ticker": "KXBTC15M-TEST",
                    "yes_price_dollars": "not-a-price",
                    "count_fp": "2.50",
                    "taker_outcome_side": "yes",
                },
            },
            receive_ts_ns=1_800_000_001_100_000_000,
        )



def test_lifecycle_refresh_applies_only_to_tracked_market() -> None:
    from kalshi_edge.bootstrap.live_kalshi import (
        LiveMarket, MarketLifecycle, _needs_market_refresh,
    )

    tracked = LiveMarket(
        ticker="KXBTC15M-CURRENT", strike=60000.0,
        open_ts_ns=1_800_000_000_000_000_000,
        close_ts_ns=1_800_000_900_000_000_000,
    )

    def event(ticker, kind):
        return MarketLifecycle(
            market_ticker=ticker, event_type=kind,
            receive_ts_ns=1_800_000_300_000_000_000,
        )

    # Series-wide settled/created events must never interrupt a healthy
    # WebSocket subscription to the current market.
    assert not _needs_market_refresh(event("KXBTC15M-OTHER", "settled"), tracked, "KXBTC15M")
    assert not _needs_market_refresh(event("KXBTC15M-OTHER", "created"), tracked, "KXBTC15M")
    assert not _needs_market_refresh(event("KXETH15M-OTHER", "activated"), tracked, "KXBTC15M")

    # Only the subscribed market's own lifecycle changes require re-discovery.
    assert _needs_market_refresh(event(tracked.ticker, "settled"), tracked, "KXBTC15M")
    assert _needs_market_refresh(event(tracked.ticker, "metadata_updated"), tracked, "KXBTC15M")

    # When no market is yet available, activation can trigger discovery,
    # but historical settlement events must not cause a reconnect storm.
    assert _needs_market_refresh(event("KXBTC15M-NEXT", "activated"), None, "KXBTC15M")
    assert not _needs_market_refresh(event("KXBTC15M-OLD", "settled"), None, "KXBTC15M")



def test_market_discovery_excludes_already_closed_active_market() -> None:
    from kalshi_edge.bootstrap.live_kalshi import KalshiLiveFeed

    feed = KalshiLiveFeed(
        CollectorSettings(key_id="dummy", private_key_path=Path("never-read.pem")),
    )
    payload = {"events": [{
        "series_ticker": "KXBTC15M",
        "markets": [
            {
                "ticker": "KXBTC15M-EXPIRED",
                "status": "active", "floor_strike": 60000.0,
                "open_time": "2026-10-26T10:00:00Z",
                "close_time": "2026-10-26T10:15:00Z",
            },
            {
                "ticker": "KXBTC15M-CURRENT",
                "status": "active", "floor_strike": 60005.0,
                "open_time": "2026-10-26T10:15:00Z",
                "close_time": "2026-10-26T10:30:00Z",
            },
        ],
    }]}
    now_ns = 1_793_009_700_000_000_000  # 2026-10-26 around 10:15 UTC
    selected = feed.market_from_events_payload(payload, now_ns=now_ns)
    assert selected is not None
    assert selected.ticker == "KXBTC15M-CURRENT"
    assert feed.market_from_events_payload(
        {"events": [dict(payload["events"][0], markets=[payload["events"][0]["markets"][0]])]},
        now_ns=now_ns,
    ) is None


def test_feed_rediscovers_after_empty_market_without_subscribing_empty_book(monkeypatch) -> None:
    import asyncio

    from kalshi_edge.bootstrap import live_kalshi

    async def run_test():
        fetched = []
        sockets = []
        wake = asyncio.Event()
        sleeps = []
        original_sleep = asyncio.sleep

        async def fetch_events(**kwargs):
            fetched.append(kwargs)
            if len(fetched) == 1:
                return {"events": []}
            return {"events": [{
                "series_ticker": "KXBTC15M",
                "markets": [{
                    "ticker": "KXBTC15M-FRESH",
                    "status": "active",
                    "floor_strike": 60000.0,
                    "open_time": "2026-10-26T00:00:00Z",
                    "close_time": "2099-10-26T00:15:00Z",
                }],
            }]}

        async def immediate_sleep(seconds):
            sleeps.append(seconds)
            await original_sleep(0)

        class FakeSocket:
            def __init__(self):
                self.sent = []

            async def __aenter__(self):
                sockets.append(self)
                return self

            async def __aexit__(self, *args):
                return False

            async def send(self, message):
                payload = json.loads(message)
                self.sent.append(payload)
                if any(
                    m["params"].get("channels") == ["orderbook_delta"]
                    for m in self.sent
                ):
                    wake.set()

            async def recv(self):
                await asyncio.Future()

        monkeypatch.setattr(live_kalshi, "fetch_open_events_payload", fetch_events)
        monkeypatch.setattr(live_kalshi, "load_private_key", lambda path: object())
        monkeypatch.setattr(live_kalshi, "create_auth_headers", lambda **kwargs: {})
        monkeypatch.setattr(live_kalshi.websockets, "connect", lambda *args, **kwargs: FakeSocket())
        monkeypatch.setattr(live_kalshi.asyncio, "sleep", immediate_sleep)

        feed = live_kalshi.KalshiLiveFeed(CollectorSettings(
            key_id="dummy", private_key_path=Path("never-read.pem"),
        ))
        dispatched = []

        async def callback(value):
            dispatched.append(value)

        task = asyncio.create_task(feed.run_forever(callback))
        try:
            await asyncio.wait_for(wake.wait(), timeout=2)
            assert len(fetched) == 2
            assert sleeps == [5.0]
            assert len(sockets) == 1
            books = [
                m for m in sockets[0].sent
                if m["params"]["channels"] == ["orderbook_delta"]
            ]
            assert len(books) == 1
            assert books[0]["params"]["market_tickers"] == ["KXBTC15M-FRESH"]
            assert len(dispatched) == 1
            assert dispatched[0].ticker == "KXBTC15M-FRESH"
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(run_test())



def test_unrelated_series_lifecycle_stream_does_not_reconnect(monkeypatch) -> None:
    import asyncio

    async def run_test() -> None:
        import asyncio

        from kalshi_edge.bootstrap import live_kalshi

        created = []
        dispatched = []
        reached = asyncio.Event()

        class FakeSocket:
            def __init__(self):
                self.sent = []
                self.messages = [
                    {"type": "market_lifecycle_v2", "msg": {
                        "market_ticker": "KXBTC15M-PAST", "event_type": "settled",
                    }},
                    {"type": "market_lifecycle_v2", "msg": {
                        "market_ticker": "KXBTC15M-FUTURE", "event_type": "created",
                    }},
                ]

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def send(self, message):
                self.sent.append(json.loads(message))

            async def recv(self):
                if self.messages:
                    return json.dumps(self.messages.pop(0))
                # A quiet connection should remain open, not spin after the test's signal.
                await asyncio.Future()

        def connect(*args, **kwargs):
            socket = FakeSocket()
            created.append(socket)
            return socket

        async def fetch_events(**kwargs):
            return {"events": [{
                "series_ticker": "KXBTC15M",
                "markets": [{
                    "ticker": "KXBTC15M-CURRENT",
                    "status": "active",
                    "floor_strike": 60000.0,
                    "open_time": "2026-10-26T11:00:00Z",
                    "close_time": "2099-10-26T11:15:00Z",
                    "open_interest_fp": "10.00",
                }],
            }]}

        monkeypatch.setattr(live_kalshi, "fetch_open_events_payload", fetch_events)
        monkeypatch.setattr(live_kalshi, "load_private_key", lambda path: object())
        monkeypatch.setattr(live_kalshi, "create_auth_headers", lambda **kwargs: {})
        monkeypatch.setattr(live_kalshi.websockets, "connect", connect)

        feed = live_kalshi.KalshiLiveFeed(CollectorSettings(
            key_id="dummy", private_key_path=Path("never-read.pem"),
        ))

        async def callback(value):
            dispatched.append(value)
            if len(dispatched) == 3:
                reached.set()

        task = asyncio.create_task(feed.run_forever(callback))
        try:
            await asyncio.wait_for(reached.wait(), timeout=2)
            # Yield the event loop so an unintended disconnect would show up.
            await asyncio.sleep(0.05)
            assert len(created) == 1
            assert len(dispatched) == 3
            assert created[0].sent
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(run_test())


def test_binance_live_feed_uses_official_closed_one_second_klines() -> None:
    from kalshi_edge.bootstrap import live_binance

    source = inspect.getsource(live_binance)
    assert "RawSegmentWriter" not in source
    assert "KalshiCollector" not in source

    feed = live_binance.BinanceLiveFeed("BTCUSDT")
    assert feed.ws_url == "wss://data-stream.binance.vision:443/ws/btcusdt@kline_1s"
    assert not [name for name in dir(feed) if any(token in name.lower() for token in ("order", "cancel", "portfolio"))]

    open_payload = {
        "e": "kline",
        "E": 1_800_000_000_500,
        "s": "BTCUSDT",
        "k": {
            "t": 1_800_000_000_000,
            "T": 1_800_000_000_999,
            "s": "BTCUSDT",
            "i": "1s",
            "o": "60000.0",
            "h": "60002.0",
            "l": "59999.0",
            "c": "60001.0",
            "v": "1.5",
            "q": "90000.0",
            "n": 4,
            "x": False,
            "V": "0.8",
            "Q": "48000.0",
        },
    }
    assert live_binance.parse_kline_message(open_payload, expected_symbol="BTCUSDT") is None

    closed_payload = {**open_payload, "k": {**open_payload["k"], "x": True}}
    bar = live_binance.parse_kline_message(closed_payload, expected_symbol="BTCUSDT")
    assert bar is not None
    assert bar.ts_ns == 1_800_000_000_000_000_000
    assert bar.close == 60001.0
    assert bar.trade_count == 4
    assert bar.taker_buy_base == 0.8



def test_binance_live_feed_logs_failures_and_recovers_on_market_data_only_endpoint(
    monkeypatch, caplog
) -> None:
    import asyncio
    import logging

    from kalshi_edge.bootstrap import live_binance

    payload = {
        "e": "kline",
        "E": 1_800_000_001_020,
        "s": "BTCUSDT",
        "k": {
            "t": 1_800_000_000_000,
            "T": 1_800_000_000_999,
            "s": "BTCUSDT",
            "i": "1s",
            "o": "60000.0", "h": "60002.0",
            "l": "59999.0", "c": "60001.0",
            "v": "1.5", "q": "90000.0",
            "n": 4, "x": False,
            "V": "0.8", "Q": "48000.0",
        },
    }
    closed_payload = {**payload, "k": {**payload["k"], "x": True}}
    attempts = []
    received = []
    ready = asyncio.Event()

    class FakeSocket:
        def __init__(self):
            self.messages = [payload, closed_payload]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def recv(self):
            if self.messages:
                return json.dumps(self.messages.pop(0))
            await asyncio.Future()

    def fake_connect(url, **kwargs):
        attempts.append(url)
        if len(attempts) == 1:
            raise OSError("simulated public websocket connection failure")
        return FakeSocket()

    monkeypatch.setattr(live_binance.websockets, "connect", fake_connect)
    feed = live_binance.BinanceLiveFeed("BTCUSDT")

    async def callback(bar):
        received.append(bar)
        ready.set()

    async def run_test():
        task = asyncio.create_task(feed.run_forever(callback))
        try:
            await asyncio.wait_for(ready.wait(), timeout=3)
            assert len(attempts) == 2
            assert attempts == [feed.ws_url, feed.ws_url]
            assert len(received) == 1
            assert received[0].close == 60001.0
            assert received[0].ts_ns == 1_800_000_000_000_000_000
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    with caplog.at_level(logging.WARNING, logger="kalshi_edge.bootstrap.live_binance"):
        asyncio.run(run_test())

    assert "Binance live feed restarting" in caplog.text
    assert "simulated public websocket connection failure" in caplog.text



def test_binance_parser_rejects_wrong_symbol_interval_and_bad_prices() -> None:
    from kalshi_edge.bootstrap.live_binance import LiveBinanceProtocolError, parse_kline_message

    base = {
        "e": "kline",
        "E": 1_800_000_000_500,
        "s": "BTCUSDT",
        "k": {
            "t": 1_800_000_000_000,
            "T": 1_800_000_000_999,
            "s": "BTCUSDT",
            "i": "1s",
            "o": "60000.0",
            "h": "60002.0",
            "l": "59999.0",
            "c": "60001.0",
            "v": "1.5",
            "q": "90000.0",
            "n": 4,
            "x": True,
            "V": "0.8",
            "Q": "48000.0",
        },
    }
    with pytest.raises(LiveBinanceProtocolError):
        parse_kline_message({**base, "s": "ETHUSDT"}, expected_symbol="BTCUSDT")
    with pytest.raises(LiveBinanceProtocolError):
        parse_kline_message({**base, "k": {**base["k"], "i": "1m"}}, expected_symbol="BTCUSDT")
    with pytest.raises(LiveBinanceProtocolError):
        parse_kline_message({**base, "k": {**base["k"], "c": "nan"}}, expected_symbol="BTCUSDT")


def test_brti_raw_and_official_trailing_average_remain_distinct():
    from kalshi_edge.bootstrap.live_kalshi import KalshiLiveFeed
    feed = KalshiLiveFeed(CollectorSettings(key_id="test", private_key_path=Path("test.pem")))
    ts = 1800000000000
    msg = {"type": "cfbenchmarks_value", "msg": {
        "index_id": "BRTI",
        "data": {"id": "BRTI", "time": ts, "value": "56317.97"},
        "avg_60s_data": {"value": "56241.32", "window_size": 60,
                         "window_start_ts_ms": ts - 60000, "window_end_ts_exclusive": ts},
        "last_60s_windowed_average_15min": {"value": "56100", "window_size": 4},
    }}
    tick, = feed.process_message(msg, receive_ts_ns=ts * 1000000)
    assert tick.value == 56317.97
    assert tick.trailing_average == 56241.32
    for bad in (None, {"value": "NaN", "window_size": 60, "window_start_ts_ms": ts-60000, "window_end_ts_exclusive": ts},
                {"value": "56241.32", "window_size": 3, "window_start_ts_ms": ts-60000, "window_end_ts_exclusive": ts},
                {"value": "56241.32", "window_size": 60, "window_start_ts_ms": ts-60000, "window_end_ts_exclusive": ts+1000}):
        msg["msg"]["avg_60s_data"] = bad
        tick, = feed.process_message(msg, receive_ts_ns=ts * 1000000)
        assert tick.value == 56317.97
        assert tick.trailing_average is None
