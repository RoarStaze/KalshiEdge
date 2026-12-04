"""Replay current promoted predictor on verified, label-free live checkpoint evidence.

No immutable forecast, settlement, model, or trading journal is rewritten.
Missing evidence is UNAVAILABLE, not an invented SKIP or a wrong prediction.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import tempfile

from .final_forecast import (
    FINAL_CHECKPOINT_SECONDS, MINIMUM_FINAL_DIRECTIONAL_PROBABILITY,
    COIN_FLIP_MAX_RISK_Z, COIN_FLIP_POLICY,
)
from .protected_holdout import load_windows, is_reserved, HOLDOUT_SIZE

CACHE = Path("research/current_history/replay.json")


def decision(p_yes: float, risk_z: float | None) -> str:
    if not math.isfinite(p_yes) or not 0 <= p_yes <= 1:
        raise ValueError("Invalid replay probability")
    if (max(p_yes, 1-p_yes) <= MINIMUM_FINAL_DIRECTIONAL_PROBABILITY
            or (risk_z is not None and risk_z <= COIN_FLIP_MAX_RISK_Z)):
        return "SKIP"
    return "ABOVE" if p_yes >= .5 else "BELOW"


def summarize(rows: list[dict]) -> dict:
    counts = Counter(r["verdict"] for r in rows)
    decided = counts["CORRECT"] + counts["INCORRECT"]
    settled = sum(r["actual_side"] is not None for r in rows)
    return dict(total_final_forecasts=len(rows), correct=counts["CORRECT"],
                incorrect=counts["INCORRECT"], settled_directional_forecasts=decided,
                accuracy=counts["CORRECT"]/decided if decided else None,
                skipped=counts["SKIP"], settled_skips=sum(
                    r["forecast"]=="SKIP" and r["actual_side"] is not None for r in rows),
                pending_settlement=len(rows)-settled, unavailable=counts["UNAVAILABLE"],
                settled_decision_coverage=decided/settled if settled else None)


def _write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, allow_nan=False, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _identity(root: Path):
    from .live import load_default_bundle
    from .signal_fusion_480 import load_active_fusion
    bundle = load_default_bundle(root)
    fusion = load_active_fusion(root, bundle.bundle_sha256)
    return bundle, fusion


def _score(root, finals, bundle, pipeline, fusion, *, progress=False):
    from .forward_feature_evidence_480 import load_forward_snapshot
    from .signal_fusion_480 import build_signal_vector
    from .final_history import _close_ns, _close_iso, _load_saved_settlement, SettlementIntegrityError
    from .types import FeatureRow

    rows = []
    features = []
    metadata = []
    required = tuple(bundle.feature_names)
    if required != tuple(pipeline.required_feature_names):
        raise ValueError("Model and pipeline feature schemas differ")
    for final in finals:
        outcome = None
        try:
            outcome = _load_saved_settlement(root, final)
        except (SettlementIntegrityError, OSError, ValueError):
            pass
        row = dict(market_ticker=final.market_ticker, market_close=_close_iso(final),
                   checkpoint_seconds=FINAL_CHECKPOINT_SECONDS,
                   actual_side=outcome.actual_side if outcome else None,
                   forecast="UNAVAILABLE", verdict="UNAVAILABLE", confidence=None,
                   directional_probability=None, p_yes=None, p_no=None,
                   reason="MISSING_VERIFIED_480S_EVIDENCE", model_version=bundle.model_version)
        rows.append(row)
        try:
            snap = load_forward_snapshot(root, final)
        except (OSError, ValueError):
            continue
        if snap.status != "FEATURES_OK" or not set(required).issubset(snap.features):
            continue
        # The old immutable risk observation is a causal input, not a label.
        # Do not replay an obsolete risk policy or guess an unrecorded risk.
        if final.coin_flip_policy != COIN_FLIP_POLICY:
            row["reason"] = "RISK_POLICY_UNAVAILABLE"
            continue
        risk = final.coin_flip_risk_z
        if risk is not None and (not math.isfinite(risk) or risk < 0):
            continue
        # Fusion may have been disabled at the original checkpoint because
        # source freshness or the exact 479-482s window failed. Older snapshots
        # cannot distinguish absent BRTI evidence from missing recording.
        remaining = (_close_ns(final)-snap.prediction_ts_ns)/1e9
        use_fusion = fusion is not None and 479 <= remaining <= 482 and risk is not None
        if use_fusion and not {"brti_distance_to_strike_bps", "brti_binance_gap_bps"}.issubset(snap.features):
            row["reason"] = "FUSION_INPUTS_UNAVAILABLE"
            continue
        features.append(FeatureRow(
            market_ticker=final.market_ticker, checkpoint_ts_ns=snap.prediction_ts_ns,
            label_yes=0, features={k:snap.features[k] for k in required},
            source_max_ts_ns=snap.source_max_ts_ns))
        metadata.append((row, snap, risk, use_fusion))
    # No actual outcome enters pipeline.predict or the fusion vector.
    for start in range(0, len(features), 64):
        selected = features[start:start+64]
        predictions = pipeline.predict(selected)
        keys = ("candidate", "kalshi_prior", "structural", "historical_ml", "residual_corrected")
        if any(k not in predictions or len(predictions[k]) != len(selected) for k in keys):
            raise ValueError("Incomplete replay model output")
        for i, (row, snap, risk, use_fusion) in enumerate(metadata[start:start+64]):
            if any(not math.isfinite(float(predictions[k][i])) or
                   not 0 <= float(predictions[k][i]) <= 1 for k in keys):
                row["reason"] = "INVALID_MODEL_OUTPUT"
                continue
            p = float(predictions["candidate"][i])
            if use_fusion:
                vector = build_signal_vector(p, snap.features, risk_z=risk)
                if vector is not None:
                    p = float(fusion.predict(vector))
            side = decision(p, risk)
            actual = row["actual_side"]
            verdict = ("SKIP" if side=="SKIP" else "PENDING" if actual is None
                       else "CORRECT" if side==actual else "INCORRECT")
            row.update(forecast=side, verdict=verdict, p_yes=p, p_no=1-p,
                       confidence=2*abs(p-.5), directional_probability=max(p,1-p),
                       reason=None)
        if progress:
            print(f"Replay {min(start+64,len(features))}/{len(features)} eligible checkpoints", flush=True)
    return rows


def replay(root: Path) -> dict:
    from .final_history import _forecasts, _close_ns
    from .live import load_default_model
    from .signal_fusion_480 import load_active_fusion
    root = Path(root).resolve()
    bundle, pipeline = load_default_model(root)
    fusion = load_active_fusion(root, bundle.bundle_sha256)
    windows = load_windows(root)
    finals = _forecasts(root)
    normal = [f for f in finals if not is_reserved(windows, _close_ns(f))]
    rows = _score(root, normal, bundle, pipeline, fusion, progress=True)
    # Never report a held-out score in descriptive history.
    data = dict(summary=summarize(rows), forecasts=rows, mode="CURRENT_REPLAY",
                model_hash=bundle.bundle_sha256, model_version=bundle.model_version,
                fusion_hash=None if fusion is None else fusion.sha256,
                created_utc=datetime.now(timezone.utc).isoformat(),
                reserved_records=len(finals)-len(normal),
                note="Retrospective, may overlap training; not independent validation.")
    _write_atomic(root/CACHE, data)
    return data


def read_replay(root: Path) -> dict:
    root = Path(root)
    try:
        data = json.loads((root/CACHE).read_text(encoding="utf-8"))
        bundle, fusion = _identity(root)
        if (data.get("model_hash") != bundle.bundle_sha256 or
                data.get("fusion_hash") != (None if fusion is None else fusion.sha256)):
            raise ValueError("Current predictor changed; regenerate replay")
        return data
    except (OSError, ValueError, RuntimeError) as exc:
        return dict(summary=summarize([]), forecasts=[], mode="CURRENT_REPLAY",
                    note=f"Replay unavailable or stale: {exc}. Run current_history locally.")


def main():
    from .config import BootstrapSettings
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=BootstrapSettings().bootstrap_dir)
    args = parser.parse_args()
    data = replay(args.root)
    print(json.dumps({k:v for k,v in data.items() if k!="forecasts"}, indent=2))


if __name__ == "__main__":
    main()
