"""One-time paired benchmark on a prospectively reserved 1000-round window."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import time

from .protected_holdout import DIRECTORY, HOLDOUT_SIZE, load_windows, ROUND_NS
from .current_history import _score, _identity, summarize


def _write_once(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        json.dump(payload, f, allow_nan=False, indent=2)


def _model(root, path=None):
    from .artifact import load_model_bundle
    from .evaluate import _verified_pipeline
    from .signal_fusion_480 import load_active_fusion
    if path is None:
        bundle, fusion = _identity(root)
    else:
        bundle = load_model_bundle(Path(path))
        fusion = load_active_fusion(root, bundle.bundle_sha256)
    return bundle, _verified_pipeline(bundle), fusion


def _pin(bundle, fusion, path):
    return dict(path=None if path is None else str(Path(path).resolve()),
                model_hash=bundle.bundle_sha256,
                fusion_hash=None if fusion is None else fusion.sha256)


def register(root: Path, candidates: list[Path]) -> dict:
    windows = load_windows(root)
    if not windows or not candidates:
        raise ValueError("Reserve a new window and supply at least one frozen candidate bundle")
    window = windows[-1]
    if (root/DIRECTORY/f"benchmark-{window['first_close_ns']}.json").exists():
        raise ValueError("This holdout has already been evaluated; reserve a fresh window")
    pins = []
    pointer = json.loads((root/"models/default.json").read_text(encoding="utf-8"))
    incumbent_path = (root / pointer["path"]).resolve()
    # Pin the incumbent artifact too, so later deployments cannot change it.
    _identity(root)
    for path in [incumbent_path, *candidates]:
        bundle, _, fusion = _model(root, path)
        if bundle.boundaries.lockbox_end_ts_ns >= window["first_close_ns"]-480*10**9:
            raise ValueError("Model development/evaluation overlaps protected period")
        if fusion is not None and fusion.training_through_ts_ns >= window["first_close_ns"]-480*10**9:
            raise ValueError("Fusion development overlaps protected period")
        pins.append(_pin(bundle, fusion, path))
    if len({(p["model_hash"], p["fusion_hash"]) for p in pins}) != len(pins):
        raise ValueError("Duplicate registered model")
    payload = dict(window=window, models=pins, registered_ns=time.time_ns())
    payload["prospectively_registered"] = payload["registered_ns"] < window["first_close_ns"]-480*10**9
    _write_once(root/DIRECTORY/f"registration-{window['first_close_ns']}.json", payload)
    return payload


def metrics(rows):
    s = summarize(rows)
    p = [r["p_yes"] for r in rows]
    y = [int(r["actual_side"]=="ABOVE") for r in rows]
    clipped = [max(1e-12,min(1-1e-12,x)) for x in p]
    s["brier"] = sum((a-b)**2 for a,b in zip(p,y))/len(y)
    s["log_loss"] = -sum(b*math.log(a)+(1-b)*math.log1p(-a)
                         for a,b in zip(clipped,y))/len(y)
    return s


def compare(root: Path) -> dict:
    from .final_history import _forecasts, _close_ns
    windows = load_windows(root)
    if not windows:
        raise ValueError("No protected holdout reserved")
    window = windows[-1]
    key = window["first_close_ns"]
    report = root/DIRECTORY/f"benchmark-{key}.json"
    if report.exists():
        return json.loads(report.read_text(encoding="utf-8"))
    reg = json.loads((root/DIRECTORY/f"registration-{key}.json").read_text(encoding="utf-8"))
    if reg["window"] != window or reg["registered_ns"] < window["created_ns"]:
        raise ValueError("Registration does not match reserved holdout")
    if time.time_ns() <= window["last_close_ns"]:
        return dict(status="COLLECTING", required=HOLDOUT_SIZE)
    finals = [f for f in _forecasts(root) if key <= _close_ns(f) <= window["last_close_ns"]]
    if {_close_ns(f) for f in finals} != {key+i*ROUND_NS for i in range(HOLDOUT_SIZE)} or len(finals)!=HOLDOUT_SIZE:
        return dict(status="INCOMPLETE_WINDOW", captured=len(finals), required=HOLDOUT_SIZE)
    results = []
    for pin in reg["models"]:
        bundle, pipeline, fusion = _model(root, pin["path"])
        if _pin(bundle, fusion, pin["path"]) != pin:
            raise ValueError("Registered model or fusion changed; comparison refused")
        rows = _score(root, finals, bundle, pipeline, fusion, progress=True)
        eligible = sum(r["p_yes"] is not None and r["actual_side"] is not None for r in rows)
        if eligible != HOLDOUT_SIZE:
            return dict(status="INCOMPLETE_VERIFIED_EVIDENCE", eligible=eligible, required=HOLDOUT_SIZE)
        results.append(dict(model_hash=pin["model_hash"], fusion_hash=pin["fusion_hash"], **metrics(rows)))
    baseline = results[0]
    # Conservative evidence filter: improve both proper scores, no loss in
    # qualified accuracy or coverage. Existing independent promotion gate
    # remains authoritative; this command never deploys or executes orders.
    eligible = [r for r in results[1:] if r["accuracy"] is not None
                and baseline["accuracy"] is not None
                and r["accuracy"] >= baseline["accuracy"]
                and r["settled_decision_coverage"] >= baseline["settled_decision_coverage"]
                and r["brier"] < baseline["brier"] and r["log_loss"] < baseline["log_loss"]]
    winner = min(eligible, key=lambda r:(r["brier"],r["log_loss"])) if eligible else baseline
    payload = dict(status="BENCHMARK_COMPLETE", window=window, markets=HOLDOUT_SIZE,
                   results=results, recommended_model_hash=winner["model_hash"],
                   prospectively_registered=reg.get("prospectively_registered", False),
                   promotion_performed=False)
    _write_once(report, payload)
    return payload


def main():
    from .config import BootstrapSettings
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--register", nargs="+", type=Path)
    args = parser.parse_args()
    print(json.dumps(register(args.root, args.register) if args.register else compare(args.root), indent=2))


if __name__ == "__main__":
    main()
