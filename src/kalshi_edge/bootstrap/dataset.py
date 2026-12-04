from __future__ import annotations

import json
import math
import os
import tempfile
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from pydantic import BaseModel, ConfigDict

from .binance_availability import BinanceAvailabilitySnapshot, latest_daily_availability_snapshot
from .binance_history import BinanceBar
from .config import BootstrapSettings
from .features import (
    HistoricalBTCState,
    HistoricalKalshiCandle,
    HistoricalKalshiState,
    HistoricalKalshiTrade,
    build_market_feature_rows,
)
from .labels import LabelNormalizationError, normalize_market_label
from .leakage import audit_dataset_rows
from .provenance import RawArtifact, sha256_file, verify_artifact, write_manifest
from .types import FeatureRow, MarketLabel


NS = 1_000_000_000
MAX_FEATURE_LOOKBACK_SECONDS = 900
DATASET_SCHEMA_VERSION = 5
# Independent revision for resumable rows. Changing data-eligibility rules must not
# reuse rows from an interrupted build created before those rules were introduced.
DATASET_CHECKPOINT_SCHEMA_VERSION = 6
# A 10x tolerance is deliberately very permissive: this is a units/scale guard,
# not a filter on ordinary cross-venue BTC price differences.
MAX_STRIKE_TO_BTC_RATIO = 10.0


class DatasetBuildError(RuntimeError):
    pass


class DatasetBuildReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    market_count: int
    row_count: int
    excluded_markets: tuple[str, ...]
    leakage_finding_count: int
    dataset_path: Path
    manifest_path: Path
    provenance_path: Path


def _canonical_json_bytes(payload: Any) -> bytes:
    return (json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")


def _atomic_write_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def _manifest_for_raw(root: Path, raw_path: Path) -> Path:
    try:
        relative = raw_path.resolve().relative_to((root / "raw").resolve())
    except ValueError as exc:
        raise DatasetBuildError(f"input is outside bootstrap raw storage: {raw_path}") from exc
    return root / "manifests" / Path(f"{relative.as_posix()}.manifest.json")


def _require_verified(path: Path, manifest_path: Path, *, label: str) -> dict[str, Any]:
    if not path.exists() or not manifest_path.exists() or not verify_artifact(path, manifest_path):
        raise DatasetBuildError(f"provenance verification failed for {label}: {path}")
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetBuildError(f"provenance manifest is unreadable for {label}: {manifest_path}") from exc
    if not isinstance(payload, dict):
        raise DatasetBuildError(f"provenance manifest is invalid for {label}: {manifest_path}")
    return payload


def _read_verified_json(root: Path, source: str, logical_name: str) -> tuple[dict[str, Any], dict[str, str]]:
    path = root / "raw" / source / logical_name
    manifest_path = root / "manifests" / source / f"{logical_name}.manifest.json"
    manifest = _require_verified(path, manifest_path, label=f"{source}/{logical_name}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetBuildError(f"verified JSON input is unreadable: {path}") from exc
    if not isinstance(payload, dict):
        raise DatasetBuildError(f"verified JSON input must be an object: {path}")
    return payload, {"path": path.relative_to(root).as_posix(), "sha256": str(manifest["sha256"])}


def _required_json_available(root: Path, source: str, logical_name: str) -> bool:
    path = root / "raw" / source / logical_name
    manifest_path = root / "manifests" / source / f"{logical_name}.manifest.json"
    data_exists = path.exists()
    manifest_exists = manifest_path.exists()
    if not data_exists and not manifest_exists:
        return False
    if data_exists != manifest_exists or not verify_artifact(path, manifest_path):
        raise DatasetBuildError(f"provenance verification failed for {source}/{logical_name}: {path}")
    return True


def _iso_to_ns(value: Any) -> int:
    if not isinstance(value, str) or not value.strip():
        raise DatasetBuildError(f"invalid ISO timestamp: {value!r}")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise DatasetBuildError(f"invalid ISO timestamp: {value!r}") from exc
    if dt.tzinfo is None:
        raise DatasetBuildError(f"timestamp must include timezone: {value!r}")
    return int(dt.timestamp() * NS)


def _float_value(value: Any, *, default: float | None = None) -> float:
    if value is None:
        if default is None:
            raise DatasetBuildError("required numeric value is missing")
        return default
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise DatasetBuildError(f"invalid numeric value: {value!r}") from exc


def _nested_number(payload: dict[str, Any], key: str, field: str, *, default: float | None = None) -> float | None:
    """Normalize archived and current Kalshi candle price fields without changing units.

    Historical OHLC uses price.close / yes_bid.close while current
    candlesticks use price.close_dollars / yes_bid.close_dollars.
    Both are fixed-point US-dollar prices per YES contract, not integer cents.
    """
    values: list[tuple[str, float]] = []
    for block_key in (key, f"{key}_dollars"):
        block = payload.get(block_key)
        if not isinstance(block, dict):
            continue
        for field_key in (f"{field}_dollars", field):
            raw = block.get(field_key)
            if raw is not None:
                values.append((f"{block_key}.{field_key}", _float_value(raw)))
    if not values:
        return default
    chosen = values[0][1]
    if any(not math.isclose(value, chosen, rel_tol=0.0, abs_tol=1e-9) for _, value in values[1:]):
        raise DatasetBuildError(f"conflicting Kalshi candle {key}.{field} dollar values")
    return chosen


def _parse_trades(payload: dict[str, Any]) -> tuple[HistoricalKalshiTrade, ...]:
    raw = payload.get("trades", [])
    if not isinstance(raw, list):
        raise DatasetBuildError("Kalshi trades payload does not contain a trades list")
    result: list[HistoricalKalshiTrade] = []
    for trade in raw:
        if not isinstance(trade, dict):
            raise DatasetBuildError("Kalshi trade row is not an object")
        side = str(trade.get("taker_side") or trade.get("taker_outcome_side") or "").lower()
        if side not in {"yes", "no"}:
            raise DatasetBuildError(f"Kalshi trade has invalid taker side: {side!r}")
        price = trade.get("yes_price_dollars")
        if price is None and trade.get("yes_price") is not None:
            price = float(trade["yes_price"]) / 100.0
        result.append(
            HistoricalKalshiTrade(
                ts_ns=_iso_to_ns(trade.get("created_time")),
                yes_price=_float_value(price),
                count=_float_value(trade.get("count_fp", trade.get("count", 0.0)), default=0.0),
                taker_side=side,
            )
        )
    return tuple(sorted(result, key=lambda item: item.ts_ns))


def _parse_candles(payload: dict[str, Any]) -> tuple[HistoricalKalshiCandle, ...]:
    raw = payload.get("candlesticks", [])
    if not isinstance(raw, list):
        raise DatasetBuildError("Kalshi candlestick payload does not contain a candlesticks list")
    result: list[HistoricalKalshiCandle] = []
    for candle in raw:
        if not isinstance(candle, dict):
            raise DatasetBuildError("Kalshi candlestick row is not an object")
        end_period_ts = candle.get("end_period_ts")
        try:
            end_ts_ns = int(end_period_ts) * NS
        except (TypeError, ValueError) as exc:
            raise DatasetBuildError(f"Kalshi candle has invalid end_period_ts: {end_period_ts!r}") from exc
        result.append(
            HistoricalKalshiCandle(
                end_ts_ns=end_ts_ns,
                yes_bid_close=_nested_number(candle, "yes_bid", "close"),
                yes_ask_close=_nested_number(candle, "yes_ask", "close"),
                price_close=_nested_number(candle, "price", "close"),
                price_high=_nested_number(candle, "price", "high"),
                price_low=_nested_number(candle, "price", "low"),
                volume=_float_value(candle.get("volume_fp", candle.get("volume", 0.0)), default=0.0),
                open_interest=_float_value(candle.get("open_interest_fp", candle.get("open_interest", 0.0)), default=0.0),
            )
        )
    return tuple(sorted(result, key=lambda item: item.end_ts_ns))


def _date_range(start_ns: int, end_ns: int) -> Iterable[date]:
    current = datetime.fromtimestamp(start_ns / NS, tz=timezone.utc).date()
    final = datetime.fromtimestamp(end_ns / NS, tz=timezone.utc).date()
    while current <= final:
        yield current
        current += timedelta(days=1)


def _file_signature(path: Path) -> tuple[int, int, int]:
    """Cheap change detector; SHA-256 is still verified before first use."""
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _required_binance_day_available(
    root: Path,
    settings: BootstrapSettings,
    day: date,
    availability: BinanceAvailabilitySnapshot | None,
    *,
    verified_days: dict[date, tuple[tuple[int, int, int], tuple[int, int, int]]] | None = None,
) -> bool:
    stem = f"{settings.binance_symbol.upper()}-1s-{day.isoformat()}"
    normalized_path = root / "normalized" / "binance" / "1s" / f"{stem}.parquet"
    normalized_manifest = root / "manifests" / "binance_normalized" / "1s" / f"{stem}.parquet.manifest.json"
    normalized_exists = normalized_path.exists()
    normalized_manifest_exists = normalized_manifest.exists()
    if normalized_exists != normalized_manifest_exists:
        raise DatasetBuildError(f"Binance normalized provenance is incomplete for {day}")
    if normalized_exists:
        # One verified Binance day serves ~96 consecutive 15-minute markets.
        # SHA-256-check it once per build and recheck whenever either file's
        # size or timestamps change. Never cache a failed verification.
        signature = (_file_signature(normalized_path), _file_signature(normalized_manifest))
        if verified_days is None or verified_days.get(day) != signature:
            if not verify_artifact(normalized_path, normalized_manifest):
                raise DatasetBuildError(f"Binance normalized provenance verification failed for {day}")
            if verified_days is not None:
                verified_days[day] = signature
        return True

    raw_path = root / "raw" / "binance" / "archive" / f"{stem}.zip"
    raw_manifest = root / "manifests" / "binance" / "archive" / f"{stem}.zip.manifest.json"
    raw_exists = raw_path.exists()
    raw_manifest_exists = raw_manifest.exists()
    if raw_exists != raw_manifest_exists:
        raise DatasetBuildError(f"Binance raw provenance is incomplete for {day}")
    if raw_exists:
        if verified_days is not None:
            verified_days.pop(day, None)
        if not verify_artifact(raw_path, raw_manifest):
            raise DatasetBuildError(f"Binance raw provenance verification failed for {day}")
        raise DatasetBuildError(f"Binance normalized history is missing for verified raw archive {day}")

    if availability is not None and day > availability.available_through_date:
        return False
    raise DatasetBuildError(f"required Binance history is missing for {day}")


class _DailyBinanceCache:
    def __init__(self, root: Path, settings: BootstrapSettings, provenance: dict[str, str], max_days: int = 3) -> None:
        self.root = root
        self.settings = settings
        self.provenance = provenance
        self.max_days = max_days
        self._cache: OrderedDict[str, tuple[BinanceBar, ...]] = OrderedDict()

    def _load_day(self, day: date) -> tuple[BinanceBar, ...]:
        try:
            import pyarrow.parquet as pq
        except ImportError as exc:
            raise DatasetBuildError("pyarrow is required to build the bootstrap dataset") from exc

        filename = f"{self.settings.binance_symbol.upper()}-1s-{day.isoformat()}.parquet"
        path = self.root / "normalized" / "binance" / "1s" / filename
        manifest_path = self.root / "manifests" / "binance_normalized" / "1s" / f"{filename}.manifest.json"
        manifest = _require_verified(path, manifest_path, label=f"normalized Binance {day}")
        metadata = manifest.get("metadata")
        if not isinstance(metadata, dict):
            raise DatasetBuildError(f"normalized Binance manifest lacks metadata: {manifest_path}")
        raw_relative = metadata.get("source_raw_path")
        raw_sha = metadata.get("source_raw_sha256")
        if not isinstance(raw_relative, str) or not isinstance(raw_sha, str):
            raise DatasetBuildError(f"normalized Binance provenance lacks source raw identity: {manifest_path}")
        raw_path = self.root / raw_relative
        raw_manifest = _manifest_for_raw(self.root, raw_path)
        raw_payload = _require_verified(raw_path, raw_manifest, label=f"raw Binance source for {day}")
        if str(raw_payload.get("sha256")) != raw_sha:
            raise DatasetBuildError(f"provenance SHA mismatch between normalized and raw Binance data for {day}")

        self.provenance[path.relative_to(self.root).as_posix()] = str(manifest["sha256"])
        self.provenance[raw_path.relative_to(self.root).as_posix()] = raw_sha
        table = pq.read_table(path)
        required = {
            "ts_ns",
            "open",
            "high",
            "low",
            "close",
            "base_volume",
            "quote_volume",
            "trade_count",
            "taker_buy_base",
            "taker_buy_quote",
        }
        if not required.issubset(table.column_names):
            missing = sorted(required.difference(table.column_names))
            raise DatasetBuildError(f"normalized Binance Parquet missing columns: {missing}")
        rows = table.select(sorted(required)).to_pylist()
        bars = tuple(
            BinanceBar(
                ts_ns=int(row["ts_ns"]),
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
                base_volume=float(row["base_volume"]),
                quote_volume=float(row["quote_volume"]),
                trade_count=int(row["trade_count"]),
                taker_buy_base=float(row["taker_buy_base"]),
                taker_buy_quote=float(row["taker_buy_quote"]),
            )
            for row in rows
        )
        previous: int | None = None
        for bar in bars:
            if previous is not None and bar.ts_ns <= previous:
                raise DatasetBuildError(f"normalized Binance timestamps are not strictly increasing for {day}")
            previous = bar.ts_ns
        return bars

    def day(self, day: date) -> tuple[BinanceBar, ...]:
        key = day.isoformat()
        if key in self._cache:
            value = self._cache.pop(key)
            self._cache[key] = value
            return value
        value = self._load_day(day)
        self._cache[key] = value
        while len(self._cache) > self.max_days:
            self._cache.popitem(last=False)
        return value

    def window(self, label: MarketLabel) -> HistoricalBTCState:
        start_ns = label.open_ts_ns - MAX_FEATURE_LOOKBACK_SECONDS * NS
        end_ns = label.close_ts_ns
        bars: list[BinanceBar] = []
        for day in _date_range(start_ns, end_ns):
            bars.extend(bar for bar in self.day(day) if start_ns <= bar.completed_ts_ns <= end_ns)
        bars.sort(key=lambda item: item.ts_ns)
        if not bars:
            raise DatasetBuildError(f"no Binance data overlaps market {label.ticker}")
        return HistoricalBTCState(bars=tuple(bars))



def _plausible_btc_strike_at_first_checkpoint(
    label: MarketLabel,
    btc: HistoricalBTCState,
    checkpoint_seconds: tuple[int, ...],
) -> bool:
    """Reject grossly mis-scaled strikes using only first-checkpoint-available BTC data.

    The official Kalshi YES/NO outcome remains authoritative. Never replace an
    anomalous published strike with a guessed Binance or post-settlement value.
    """
    if not checkpoint_seconds or not math.isfinite(label.strike) or label.strike <= 0:
        return False
    first_checkpoint_ns = label.close_ts_ns - max(checkpoint_seconds) * NS
    reference = next(
        (
            bar.close
            for bar in reversed(btc.bars)
            if bar.completed_ts_ns <= first_checkpoint_ns
            and math.isfinite(bar.close)
            and bar.close > 0
        ),
        None,
    )
    if reference is None:
        return False
    return (
        reference / MAX_STRIKE_TO_BTC_RATIO
        <= label.strike
        <= reference * MAX_STRIKE_TO_BTC_RATIO
    )


def _flatten_rows(rows: list[FeatureRow]) -> list[dict[str, Any]]:
    feature_names = sorted({name for row in rows for name in row.features})
    source_names = sorted({name for row in rows for name in row.source_max_ts_ns})
    flattened: list[dict[str, Any]] = []
    for row in rows:
        record: dict[str, Any] = {
            "market_ticker": row.market_ticker,
            "market_date": row.market_date,
            "split_group_id": row.split_group_id,
            "checkpoint_ts_ns": row.checkpoint_ts_ns,
            "label_yes": row.label_yes,
        }
        record.update({name: float(row.features.get(name, 0.0)) for name in feature_names})
        record.update({f"source_ts__{name}": row.source_max_ts_ns.get(name) for name in source_names})
        flattened.append(record)
    return flattened


def _write_parquet_atomic(path: Path, records: list[dict[str, Any]]) -> None:
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise DatasetBuildError("pyarrow is required to build the bootstrap dataset") from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    os.close(descriptor)
    temp_path = Path(temp_name)
    try:
        table = pa.Table.from_pylist(records)
        pq.write_table(table, temp_path, compression="zstd")
        with temp_path.open("rb+") as handle:
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            temp_path.unlink()




def _dataset_checkpoint_path(root: Path) -> Path:
    return root / "checkpoints" / "dataset-build.jsonl"


def _load_dataset_checkpoints(
    root: Path, settings: BootstrapSettings, *,
    progress_callback: Callable[[int, int, str, str], None] | None = None,
) -> dict[str, dict[str, Any]]:
    """Load durable per-market rows only when every recorded input still matches."""
    path = _dataset_checkpoint_path(root)
    if not path.exists():
        return {}
    try:
        raw = path.read_bytes()
    except OSError:
        return {}
    records: dict[str, dict[str, Any]] = {}
    valid_end = 0
    # A daily source can appear in thousands of per-market checkpoints.
    # Its SHA is still checked on each replay, but never redundantly hashed
    # for each checkpoint record while its file identity is unchanged.
    seen_hashes: dict[Path, tuple[tuple[int, int, int], str]] = {}
    lines = raw.splitlines(keepends=True)
    if progress_callback is not None and lines:
        progress_callback(0, len(lines), "Verifying saved dataset checkpoints", "checkpoints")
    for index, line in enumerate(lines, start=1):
        next_end = valid_end + len(line)
        try:
            item = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            # A process may have been interrupted while appending the last line.
            if next_end == len(raw) and not line.endswith(b"\n"):
                try:
                    with path.open("rb+") as handle:
                        handle.truncate(valid_end)
                        handle.flush()
                        os.fsync(handle.fileno())
                except OSError:
                    return {}
                break
            path.unlink(missing_ok=True)
            return {}
        if (
            not isinstance(item, dict)
            or item.get("schema") != DATASET_CHECKPOINT_SCHEMA_VERSION
            or item.get("checkpoint_seconds") != list(settings.checkpoint_seconds)
            or item.get("binance_symbol") != settings.binance_symbol
            or not isinstance(item.get("ticker"), str)
            or not isinstance(item.get("rows"), list)
            or not isinstance(item.get("inputs"), dict)
        ):
            path.unlink(missing_ok=True)
            return {}
        for relative, expected_sha in item["inputs"].items():
            if not isinstance(relative, str) or not isinstance(expected_sha, str):
                path.unlink(missing_ok=True)
                return {}
            source = (root / relative).resolve()
            try:
                source.relative_to(root.resolve())
            except ValueError:
                path.unlink(missing_ok=True)
                return {}
            if not source.is_file():
                path.unlink(missing_ok=True)
                return {}
            signature = _file_signature(source)
            cached = seen_hashes.get(source)
            if cached is not None and cached[0] == signature:
                actual_sha = cached[1]
            else:
                actual_sha = sha256_file(source)
                seen_hashes[source] = signature, actual_sha
            if actual_sha != expected_sha:
                # Never reuse partial work against changed/missing source data.
                path.unlink(missing_ok=True)
                return {}
        records[item["ticker"]] = item
        valid_end = next_end
        if progress_callback is not None:
            progress_callback(index, len(lines), item["ticker"], "checkpoints")
    return records


def _append_dataset_checkpoint(
    root: Path,
    settings: BootstrapSettings,
    ticker: str,
    rows: list[FeatureRow] | tuple[FeatureRow, ...],
    inputs: dict[str, str],
) -> None:
    path = _dataset_checkpoint_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    item = {
        "schema": DATASET_CHECKPOINT_SCHEMA_VERSION,
        "ticker": ticker,
        "checkpoint_seconds": list(settings.checkpoint_seconds),
        "binance_symbol": settings.binance_symbol,
        "inputs": dict(sorted(inputs.items())),
        "rows": [row.model_dump(mode="json") for row in rows],
    }
    with path.open("ab") as handle:
        handle.write(_canonical_json_bytes(item))
        handle.flush()
        os.fsync(handle.fileno())


def build_dataset(
    root: Path,
    settings: BootstrapSettings | None = None,
    *,
    progress_callback: Callable[[int, int, str, str], None] | None = None,
) -> DatasetBuildReport:
    root = root.resolve()
    settings = settings or BootstrapSettings(bootstrap_dir=root)
    if settings.bootstrap_dir.resolve() != root:
        raise DatasetBuildError("bootstrap settings root does not match requested dataset root")

    # Pruned historical raw trades cannot reproduce the existing verified dataset.
    # Fail before writing anything rather than silently shrinking features.parquet.
    from ..storage_maintenance import is_historical_trade_history_pruned
    if is_historical_trade_history_pruned(root):
        raise DatasetBuildError(
            "historical raw Kalshi trades are pruned; dataset rebuild blocked to "
            "protect the existing verified features.parquet. Restore the verified "
            "raw trade records and manifests before rebuilding."
        )

    market_root = root / "raw" / "kalshi" / "markets"
    if not market_root.exists():
        raise DatasetBuildError("Kalshi backfill must be completed before dataset build")

    from .protected_holdout import load_windows, is_reserved
    protected_windows = load_windows(root)
    labels: list[MarketLabel] = []
    excluded: list[str] = []
    provenance: dict[str, str] = {}
    market_payloads: dict[str, dict[str, Any]] = {}
    market_paths = sorted(market_root.glob("*.json"))
    # This integrity pass can take time for tens of thousands of markets.
    # Publish its true file count before reading the first manifest.
    if progress_callback is not None and market_paths:
        progress_callback(0, len(market_paths), "Starting market-file verification", "labels")
    for file_index, market_path in enumerate(market_paths, start=1):
        logical = f"markets/{market_path.name}"
        payload, identity = _read_verified_json(root, "kalshi", logical)
        provenance[identity["path"]] = identity["sha256"]
        ticker = market_path.stem
        try:
            label = normalize_market_label(payload)
        except LabelNormalizationError:
            excluded.append(ticker)
            if progress_callback is not None:
                progress_callback(file_index, len(market_paths), ticker, "labels")
            continue
        if is_reserved(protected_windows, label.close_ts_ns):
            excluded.append(ticker)
            if progress_callback is not None:
                progress_callback(file_index, len(market_paths), ticker, "labels")
            continue
        labels.append(label)
        market_payloads[label.ticker] = payload
        if progress_callback is not None:
            progress_callback(file_index, len(market_paths), ticker, "labels")
    labels.sort(key=lambda item: (item.open_ts_ns, item.ticker))
    if not labels:
        raise DatasetBuildError("no valid settled KXBTC15M markets are available for dataset build")
    # A separate market-feature pass follows: reset its counter explicitly,
    # rather than confusing verification completion with feature completion.
    if progress_callback is not None:
        progress_callback(0, len(labels), "Starting market feature processing", "markets")

    availability = latest_daily_availability_snapshot(root)
    if availability is not None:
        provenance[availability.path.as_posix()] = availability.sha256

    btc_cache = _DailyBinanceCache(root, settings, provenance)
    verified_binance_days: dict[date, tuple[tuple[int,int,int],tuple[int,int,int]]] = {}
    saved = _load_dataset_checkpoints(
        root, settings, progress_callback=progress_callback,
    )
    for label in labels:
        if label.ticker not in saved:
            continue
        item = saved[label.ticker]
        provenance.update({str(key): str(value) for key, value in item["inputs"].items()})
    rows: list[FeatureRow] = [
        FeatureRow.model_validate(row)
        for label in labels
        for row in saved.get(label.ticker, {}).get("rows", [])
    ]
    included_market_count = sum(label.ticker in saved for label in labels)
    total_markets = len(labels)
    def report_progress(completed: int, ticker: str) -> None:
        if progress_callback is not None:
            progress_callback(completed, total_markets, ticker, "markets")

    for market_index, label in enumerate(labels, start=1):
        if label.ticker in saved:
            report_progress(market_index, label.ticker)
            continue
        provenance_before_market = set(provenance)
        trades_name = f"trades/{label.ticker}.json"
        candles_name = f"candlesticks/{label.ticker}.json"
        trades_available = _required_json_available(root, "kalshi", trades_name)
        candles_available = _required_json_available(root, "kalshi", candles_name)
        if not trades_available or not candles_available:
            excluded.append(label.ticker)
            report_progress(market_index, label.ticker)
            continue

        required_days = tuple(
            _date_range(
                label.open_ts_ns - MAX_FEATURE_LOOKBACK_SECONDS * NS,
                label.close_ts_ns,
            )
        )
        if not all(
            _required_binance_day_available(
                root, settings, day, availability,
                verified_days=verified_binance_days,
            ) for day in required_days
        ):
            excluded.append(label.ticker)
            report_progress(market_index, label.ticker)
            continue

        trades_payload, trades_identity = _read_verified_json(root, "kalshi", trades_name)
        candles_payload, candles_identity = _read_verified_json(root, "kalshi", candles_name)
        provenance[trades_identity["path"]] = trades_identity["sha256"]
        provenance[candles_identity["path"]] = candles_identity["sha256"]
        kalshi = HistoricalKalshiState(
            trades=_parse_trades(trades_payload),
            candles=_parse_candles(candles_payload),
        )
        btc = btc_cache.window(label)
        if not _plausible_btc_strike_at_first_checkpoint(label, btc, settings.checkpoint_seconds):
            excluded.append(label.ticker)
            report_progress(market_index, label.ticker)
            continue
        market_rows = build_market_feature_rows(
            label,
            kalshi,
            btc,
            checkpoint_seconds=settings.checkpoint_seconds,
        )
        rows.extend(market_rows)
        included_market_count += 1
        market_input = root / "raw" / "kalshi" / "markets" / f"{label.ticker}.json"
        market_input_relative = market_input.relative_to(root).as_posix()
        market_inputs = {
            key: value for key, value in provenance.items()
            if key not in provenance_before_market
        }
        market_inputs[market_input_relative] = sha256_file(market_input)
        _append_dataset_checkpoint(root, settings, label.ticker, market_rows, market_inputs)
        report_progress(market_index, label.ticker)

    if progress_callback is not None:
        progress_callback(total_markets, total_markets, "validating leakage and writing artifacts", "finalizing")

    if included_market_count == 0 or not rows:
        raise DatasetBuildError("no markets with complete required history are available for dataset build")

    audit = audit_dataset_rows(rows)
    if not audit.passed:
        sample = "; ".join(f"{item.code}: {item.detail}" for item in audit.findings[:5])
        raise DatasetBuildError(f"leakage audit failed with {audit.finding_count} finding(s): {sample}")

    if load_windows(root) != protected_windows:
        raise DatasetBuildError("Protected holdout changed during build; retry")
    records = _flatten_rows(rows)
    dataset_path = root / "derived" / "features.parquet"
    _write_parquet_atomic(dataset_path, records)
    dataset_sha = sha256_file(dataset_path)
    manifest_relative = Path("manifests") / "dataset" / "features.parquet.manifest.json"
    artifact = RawArtifact(
        path=dataset_path.relative_to(root),
        manifest_path=manifest_relative,
        sha256=dataset_sha,
        source="bootstrap_dataset",
        retrieval_ts_utc=datetime.now(timezone.utc).isoformat(),
        byte_count=dataset_path.stat().st_size,
        metadata={
            "schema_version": DATASET_SCHEMA_VERSION,
            "row_count": len(rows),
            "market_count": included_market_count,
            "checkpoint_seconds": list(settings.checkpoint_seconds),
            "feature_names": sorted(rows[0].features),
            "target_column": "label_yes",
            "split_group_column": "split_group_id",
            "leakage_finding_count": audit.finding_count,
        },
    )
    manifest_path = write_manifest(root, artifact)

    provenance_path = root / "derived" / "features.provenance.json"
    provenance_payload = {
        "schema_version": DATASET_SCHEMA_VERSION,
        "dataset_path": dataset_path.relative_to(root).as_posix(),
        "dataset_sha256": dataset_sha,
        "market_count": included_market_count,
        "row_count": len(rows),
        "checkpoint_seconds": list(settings.checkpoint_seconds),
        "leakage_finding_count": audit.finding_count,
        "inputs": [
            {"path": path, "sha256": sha}
            for path, sha in sorted(provenance.items())
        ],
    }
    _atomic_write_bytes(provenance_path, _canonical_json_bytes(provenance_payload))
    _dataset_checkpoint_path(root).unlink(missing_ok=True)

    return DatasetBuildReport(
        market_count=included_market_count,
        row_count=len(rows),
        excluded_markets=tuple(sorted(excluded)),
        leakage_finding_count=audit.finding_count,
        dataset_path=dataset_path,
        manifest_path=manifest_path,
        provenance_path=provenance_path,
    )
