from unittest import TestCase
from unittest.mock import Mock, patch

import httpx
from kalshi_edge.bootstrap.event_chart import EventChart, _latest_point

EVENT = "KXBTC15M-26DEC030300"
MARKET = EVENT + "-00"
CLOSE_MS = 1796284800000
NOW_MS = 1796284205000


def response():
    # Captured exchange chart points for the December 3 01:45–02:00 CST round.
    return {"live_data": {"type": "crypto", "is_historical": False, "details": {
        "coin": "BTC", "event_ticker": EVENT, "maturity_ts_ms": CLOSE_MS,
        "timeseries": [{"t": 1796284203000, "v": 56234.41566666668},
                       {"t": 1796284202000, "v": 56236.34200000002}],
    }}}


class EventChartTests(TestCase):
    def test_matches_event_and_source_second(self):
        data = response()
        point = _latest_point(data, EVENT, CLOSE_MS, NOW_MS)
        self.assertEqual(point, {"source_ts_ms": 1796284203000, "value": 56234.41566666668})
        self.assertIsNone(_latest_point(data, EVENT, CLOSE_MS, NOW_MS + 6000))
        self.assertIsNone(_latest_point(data, EVENT, CLOSE_MS, NOW_MS - 5000))
        self.assertIsNone(_latest_point(data, EVENT, CLOSE_MS + 900000, NOW_MS))
        self.assertIsNone(_latest_point(data, "KXBTC15M-26DEC030315", CLOSE_MS, NOW_MS))
        data["live_data"]["is_historical"] = True
        self.assertIsNone(_latest_point(data, EVENT, CLOSE_MS, NOW_MS))

    @patch("kalshi_edge.bootstrap.event_chart.threading.Thread")
    @patch("kalshi_edge.bootstrap.event_chart.time.time_ns", return_value=NOW_MS * 1_000_000)
    @patch("kalshi_edge.bootstrap.event_chart.httpx.get")
    def test_shared_nonblocking_refresh_and_rollover(self, get, _now, thread):
        get.return_value = Mock(json=response)
        chart = EventChart()
        def read(ticker=MARKET, close=CLOSE_MS):
            return chart.snapshot(ticker, close * 1_000_000)
        self.assertIsNone(read())
        self.assertIsNone(read())
        thread.assert_called_once()
        work = thread.call_args.kwargs
        work["target"](*work["args"])
        get.assert_called_once_with(
            f"https://external-api.kalshi.com/trade-api/v2/live_data/events/{EVENT}",
            params={"range": "15min"}, timeout=3.0,
        )
        self.assertEqual(read()["market_ticker"], MARKET)
        self.assertEqual(thread.call_count, 1)
        self.assertIsNone(read("KXBTC15M-26DEC030315-15", CLOSE_MS + 900000))
        self.assertEqual(thread.call_count, 2)
        # A late response for the previous market cannot fill the new market's cache.
        work["target"](*work["args"])
        self.assertIsNone(read("KXBTC15M-26DEC030315-15", CLOSE_MS + 900000))
        get.side_effect = httpx.ReadTimeout("timeout")
        work = thread.call_args.kwargs
        work["target"](*work["args"])
        self.assertIsNone(read("KXBTC15M-26DEC030315-15", CLOSE_MS + 900000))
