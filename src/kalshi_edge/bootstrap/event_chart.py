"""Read-only fallback for the BTC dashboard when its published average is missing."""
import math
import re
import threading
import time

import httpx


def _latest_point(payload, event, close_ms, now_ms):
    live = payload.get("live_data") if isinstance(payload, dict) else None
    if not isinstance(live, dict) or live.get("type") != "crypto" or live.get("is_historical"):
        return None
    details = live.get("details")
    if (not isinstance(details, dict) or details.get("coin") != "BTC"
            or details.get("event_ticker") != event or details.get("maturity_ts_ms") != close_ms):
        return None
    points = details.get("timeseries")
    if not isinstance(points, list):
        return None
    latest = None
    for point in points:
        if not isinstance(point, dict):
            continue
        ts, value = point.get("t"), point.get("v")
        if (type(ts) is int and close_ms - 900_000 <= ts < close_ms
                and now_ms - 6000 <= ts <= now_ms and type(value) in (float, int)
                and value > 0 and math.isfinite(value)
                and (latest is None or ts > latest["source_ts_ms"])):
            latest = {"source_ts_ms": ts, "value": value}
    return latest


class EventChart:
    """Share one outstanding chart request across local dashboard viewers."""

    def __init__(self):
        self._lock = threading.Lock()
        self._busy = False
        self._key = None
        self._next_request = 0.0
        self._point = None

    def snapshot(self, market_ticker, close_ns):
        match = re.fullmatch(r"(KXBTC15M-[0-9]{2}[A-Z]{3}[0-9]{6})-[0-9]{2}", market_ticker or "")
        if not match or not isinstance(close_ns, int):
            return None
        close_ms = round(close_ns / 1_000_000)
        key = (market_ticker, close_ms)
        with self._lock:
            if key != self._key:
                self._key, self._point, self._next_request = key, None, 0.0
            if not self._busy and time.monotonic() >= self._next_request:
                self._busy = True
                threading.Thread(target=self._refresh, args=(key, match[1]), daemon=True).start()
            return self._point

    def _refresh(self, key, event):
        point = None
        try:
            response = httpx.get(
                f"https://external-api.kalshi.com/trade-api/v2/live_data/events/{event}",
                params={"range": "15min"}, timeout=3.0,
            )
            response.raise_for_status()
            point = _latest_point(response.json(), event, key[1], time.time_ns() // 1_000_000)
        except (httpx.HTTPError, ValueError, OverflowError):
            pass
        finally:
            with self._lock:
                if self._key == key:
                    if point and (not self._point or point["source_ts_ms"] > self._point["source_ts_ms"]):
                        self._point = {**point, "market_ticker": key[0]}
                    self._next_request = time.monotonic() + 1.0
                self._busy = False
