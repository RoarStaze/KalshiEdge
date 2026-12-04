"""Permanent prospective KXBTC15M holdout windows, separate from training."""
from __future__ import annotations

import json
import os
from pathlib import Path
import time

ROUND_NS = 900 * 10**9
HOLDOUT_SIZE = 1000
DIRECTORY = Path("research/protected_holdout")


def load_windows(root: Path) -> list[dict]:
    windows = []
    for path in sorted((Path(root) / DIRECTORY).glob("window-*.json")):
        obj = json.loads(path.read_text(encoding="utf-8"))
        first, last, created = (obj[k] for k in (
            "first_close_ns", "last_close_ns", "created_ns"))
        if (obj.get("size") != HOLDOUT_SIZE or type(first) is not int
                or type(last) is not int or type(created) is not int
                or first % ROUND_NS or first - 480 * 10**9 <= created
                or last != first + (HOLDOUT_SIZE - 1) * ROUND_NS
                or path.name != f"window-{first:020d}.json"
                or (windows and first <= windows[-1]["last_close_ns"])):
            raise ValueError(f"Invalid protected holdout manifest: {path}")
        windows.append(obj)
    return windows


def is_reserved(windows: list[dict], close_ns: int) -> bool:
    return any(w["first_close_ns"] <= close_ns <= w["last_close_ns"] for w in windows)


def reserve(root: Path, *, now_ns: int | None = None, rotate: bool = False) -> dict:
    now_ns = time.time_ns() if now_ns is None else now_ns
    windows = load_windows(root)
    if windows and not rotate:
        return windows[-1]
    if windows and now_ns <= windows[-1]["last_close_ns"]:
        raise ValueError("Current protected window has not ended")
    first = (now_ns // ROUND_NS + 2) * ROUND_NS
    obj = dict(first_close_ns=first, last_close_ns=first+(HOLDOUT_SIZE-1)*ROUND_NS,
               created_ns=now_ns, size=HOLDOUT_SIZE)
    folder = Path(root) / DIRECTORY
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"window-{first:020d}.json"
    try:
        with path.open("x", encoding="utf-8") as f:
            json.dump(obj, f, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
    except FileExistsError:
        return load_windows(root)[-1]
    return obj


def assert_training_dataset_clean(root: Path, dataset_path: Path) -> None:
    windows = load_windows(root)
    if not windows:
        return
    import pyarrow.parquet as pq
    table = pq.read_table(dataset_path, columns=["checkpoint_ts_ns", "seconds_remaining"])
    for batch in table.to_batches():
        for ts, remaining in zip(batch.column(0).to_pylist(), batch.column(1).to_pylist()):
            if ts is None or remaining is None:
                raise ValueError("Cannot verify training checkpoint against protected holdout")
            close = int(ts) + round(float(remaining)*10**9)
            if is_reserved(windows, close):
                raise ValueError("Protected holdout is present in training parquet; rebuild dataset before training")


def main():
    import argparse
    from .config import BootstrapSettings
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--rotate", action="store_true")
    args = parser.parse_args()
    print(json.dumps(reserve(args.root, rotate=args.rotate), indent=2))


if __name__ == "__main__":
    main()
