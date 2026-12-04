"""Read-only, bounded recording of validated BTC15M market-data evidence."""
from __future__ import annotations

import json
import logging
import queue
import shutil
import threading
import time
import uuid
from pathlib import Path

LOG = logging.getLogger(__name__)
FIELDS = {
    "orderbook_snapshot": ("market_ticker", "yes_dollars_fp", "no_dollars_fp", "ts_ms", "ts"),
    "orderbook_delta": ("market_ticker", "side", "price_dollars", "delta_fp", "ts_ms", "ts"),
    "trade": ("market_ticker", "trade_id", "yes_price_dollars", "no_price_dollars",
              "count_fp", "taker_side", "taker_outcome_side", "ts_ms", "ts"),
}


class MomentumRecorder:
    """One writer per process. Missing end/ordinal means incomplete segment.

    Producer is the existing WebSocket task; it never waits for disk I/O.
    Only public market fields are retained. No credentials or order actions.
    """
    def __init__(self, root: Path, *, queue_size=32768, min_free_bytes=2*1024**3):
        self.path = Path(root) / "momentum" / "kalshi" / (uuid.uuid4().hex + ".jsonl")
        self._queue = queue.Queue(maxsize=queue_size)
        self._stop = threading.Event()
        self._disabled = threading.Event()
        self._min_free = min_free_bytes
        self._segment = None
        self._ticker = None
        self._ordinal = 0
        self._worker = threading.Thread(target=self._write, name="momentum-capture", daemon=True)
        self._worker.start()

    @property
    def disabled(self):
        return self._disabled.is_set()

    def _disable(self, reason):
        if not self.disabled:
            self._disabled.set()
            LOG.error("MOMENTUM CAPTURE DISABLED: %s; current segment may be incomplete", reason)

    def _record(self, kind, payload, received):
        if self.disabled or self._stop.is_set() or self._segment is None:
            return
        row = {"schema": 1, "venue": "kalshi", "ticker": self._ticker,
               "segment": self._segment, "ordinal": self._ordinal,
               "kind": kind, "receive_ts_ns": received, "payload": payload}
        try:
            self._queue.put_nowait(row)
            self._ordinal += 1
        except queue.Full:
            self._disable("writer queue overflow")

    def begin(self, market):
        if self.disabled:
            return
        try:
            self.end()
            self._ticker = market.ticker
            if not self._ticker.startswith("KXBTC15M-"):
                self._ticker = None
                return
            self._segment = uuid.uuid4().hex
            self._ordinal = 0
            self._record("start", {"strike": market.strike, "open_ts_ns": market.open_ts_ns,
                         "close_ts_ns": market.close_ts_ns, "book_price_convention": "yes"},
                         time.time_ns())
        except Exception as exc:
            self._disable(type(exc).__name__)

    def frame(self, payload, events, receive_ts_ns):
        if self.disabled or self._segment is None:
            return
        try:
            kind = payload.get("type")
            msg = payload.get("msg") or {}
            if kind in FIELDS:
                if msg.get("market_ticker") != self._ticker:
                    return
                clean = {k: payload[k] for k in ("sid", "seq", "sending_ts_ms") if k in payload}
                clean["msg"] = {k: msg[k] for k in FIELDS[kind] if k in msg}
                self._record(kind, clean, receive_ts_ns)
            elif kind == "cfbenchmarks_value" and msg.get("index_id") == "BRTI":
                for event in events:
                    self._record("brti", {"source_ts_ns": event.source_ts_ns,
                        "value": event.value, "trailing_average": event.trailing_average},
                        receive_ts_ns)
        except Exception as exc:
            self._disable(type(exc).__name__)

    def end(self):
        if self._segment is not None:
            self._record("end", {}, time.time_ns())
        self._segment = None
        self._ticker = None

    def close(self):
        self.end()
        self._stop.set()
        self._worker.join(timeout=3)
        if self._worker.is_alive():
            self._disable("writer shutdown timeout")

    def _write(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(self.path.parent).free < self._min_free:
                self._disable("disk reserve reached")
                return
            with self.path.open("x", encoding="utf-8") as out:
                LOG.info("MOMENTUM CAPTURE: %s", self.path)
                next_disk_check = time.monotonic() + 5
                while not self._stop.is_set() or not self._queue.empty():
                    try:
                        row = self._queue.get(timeout=.25)
                    except queue.Empty:
                        continue
                    if time.monotonic() >= next_disk_check:
                        if shutil.disk_usage(self.path.parent).free < self._min_free:
                            self._disable("disk reserve reached")
                            return
                        next_disk_check = time.monotonic() + 5
                    batch = [row]
                    for _ in range(511):
                        try:
                            batch.append(self._queue.get_nowait())
                        except queue.Empty:
                            break
                    out.writelines(json.dumps(item, separators=(",", ":"), allow_nan=False)+"\n"
                                   for item in batch)
                    out.flush()
        except Exception as exc:
            self._disable(type(exc).__name__)
