"""Development-only Plato's Key inspired BTC15M experiment.

No promotion, order submission, or lockbox access. Run as a module.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class Key:
    rotation: np.ndarray
    scale: float

    def transform(self, donor):
        donor = np.asarray(donor, dtype=float)
        if donor.ndim != 2 or donor.shape[1] != self.rotation.shape[0]:
            raise ValueError("incompatible donor dimensions")
        if not np.isfinite(donor).all():
            raise ValueError("nonfinite donor")
        return self.scale * donor @ self.rotation


def fit_key(donor, recipient):
    """Uncentered scaled orthogonal Procrustes on matched historical anchors."""
    x, y = np.asarray(donor, dtype=float), np.asarray(recipient, dtype=float)
    if x.ndim != 2 or x.shape != y.shape or x.shape[0] < x.shape[1] or not x.shape[1]:
        raise ValueError("need paired anchors of identical width")
    if not np.isfinite(x).all() or not np.isfinite(y).all():
        raise ValueError("nonfinite anchors")
    energy = float(np.sum(x * x))
    if energy <= 1e-12 or float(np.sum(y * y)) <= 1e-12:
        raise ValueError("degenerate anchors")
    u, singular, vt = np.linalg.svd(x.T @ y, full_matrices=False)
    scale = float(singular.sum() / energy)
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError("degenerate alignment")
    return Key(u @ vt, scale)


def research_folds(n):
    """Three expanding windows; four disjoint stages with four-market embargoes."""
    if n < 600:
        raise ValueError("at least 600 unique development markets required")
    width = n // 10
    folds = []
    for k in range(3):
        start = n - (3 - k) * width
        cal_start = start - width
        fusion_start = cal_start - width
        folds.append((
            np.arange(0, fusion_start - 4),
            np.arange(fusion_start, cal_start - 4),
            np.arange(cal_start, start - 4),
            np.arange(start, n if k == 2 else start + width),
        ))
    return folds


def _logit(p):
    p = np.clip(p, 1e-7, 1 - 1e-7)
    return np.log(p / (1 - p))


def _sigmoid(z):
    return 1 / (1 + np.exp(-np.clip(z, -40, 40)))


def _metrics(y, p):
    qualified = np.maximum(p, 1 - p) >= .69
    right = (p >= .5) == y
    ece = 0.
    for i in range(10):
        mask = np.minimum((p * 10).astype(int), 9) == i
        if mask.any():
            ece += mask.mean() * abs(p[mask].mean() - y[mask].mean())
    return dict(n=len(y), accuracy=float(right.mean()),
                brier=float(np.mean((p - y) ** 2)),
                log_loss=float(np.mean(np.logaddexp(0, _logit(p)) - y * _logit(p))),
                ece=float(ece), coverage=float(qualified.mean()),
                qualified=int(qualified.sum()),
                qualified_accuracy=float(right[qualified].mean()) if qualified.any() else None)


def run_experiment(x, y, groups, *, seed=73115):
    """Fit encoders, alignment/fusion, calibration, then score chronological validation."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.neural_network import MLPClassifier
    from sklearn.preprocessing import StandardScaler

    x, y = np.asarray(x, dtype=float), np.asarray(y)
    if x.ndim != 2 or y.shape != (len(x),) or not np.isfinite(x).all() or not np.isin(y, [0, 1]).all():
        raise ValueError("invalid feature matrix or binary outcomes")
    if set(groups) != {"momentum", "volatility", "market"}:
        raise ValueError("three specialist feature groups required")
    for indices in groups.values():
        if not len(indices) or min(indices) < 0 or max(indices) >= x.shape[1]:
            raise ValueError("invalid specialist columns")

    names = ("full_mlp", "probability_ensemble", "unaligned_mean",
             "aligned_mean", "unaligned_concat", "aligned_swap")
    pooled = {name: [] for name in names}
    labels, reports = [], []
    for fold, (enc, fusion, cal, val) in enumerate(research_folds(len(y))):
        if any(len(np.unique(y[idx])) != 2 for idx in (enc, fusion, cal)):
            raise ValueError("training stage lacks both outcome classes")

        def train(cols, offset):
            scaler = StandardScaler().fit(x[enc][:, cols])
            model = MLPClassifier(hidden_layer_sizes=(16,), activation="tanh",
                                  alpha=.01, max_iter=120, random_state=seed + offset)
            model.fit(scaler.transform(x[enc][:, cols]), y[enc])
            return scaler, model, cols

        def hidden(fitted, idx):
            scaler, model, cols = fitted
            return np.tanh(scaler.transform(x[idx][:, cols]) @ model.coefs_[0]
                           + model.intercepts_[0])

        def output(fitted, h):
            model = fitted[1]
            return _sigmoid((h @ model.coefs_[1] + model.intercepts_[1]).ravel())

        specialists = [train(groups[name], i + 1) for i, name in
                       enumerate(("momentum", "volatility", "market"))]
        full = train(list(range(x.shape[1])), 0)
        anchors = [hidden(m, fusion) for m in specialists]
        keys = [fit_key(h, anchors[0]) for h in anchors[1:]]

        def representations(idx):
            hs = [hidden(m, idx) for m in specialists]
            aligned = [hs[0]] + [key.transform(h) for key, h in zip(keys, hs[1:])]
            return hs, aligned

        def features(idx):
            hs, aligned = representations(idx)
            return {"unaligned_mean": np.mean(hs, axis=0),
                    "aligned_mean": np.mean(aligned, axis=0),
                    "unaligned_concat": np.concatenate(hs, axis=1)}

        heads = {name: LogisticRegression(max_iter=500).fit(h, y[fusion])
                 for name, h in features(fusion).items()}

        def scores(idx):
            hs, aligned = representations(idx)
            values = {name: head.predict_proba(features(idx)[name])[:, 1]
                      for name, head in heads.items()}
            values["full_mlp"] = output(full, hidden(full, idx))
            values["probability_ensemble"] = np.mean(
                [output(m, h) for m, h in zip(specialists, hs)], axis=0)
            # Actual hidden-state substitution into the frozen recipient head.
            values["aligned_swap"] = np.mean(
                [output(specialists[0], h) for h in aligned], axis=0)
            return values

        calibration, validation = scores(cal), scores(val)
        results = {}
        for name in names:
            calibrator = LogisticRegression(max_iter=500).fit(
                _logit(calibration[name]).reshape(-1, 1), y[cal])
            p = calibrator.predict_proba(_logit(validation[name]).reshape(-1, 1))[:, 1]
            pooled[name].extend(p)
            results[name] = _metrics(y[val], p)
        labels.extend(y[val])
        reports.append({"fold": fold + 1, "encoder": len(enc), "fusion": len(fusion),
                        "calibration": len(cal), "validation": len(val), "metrics": results,
                        "alignment_scales": [key.scale for key in keys]})
    return {"status": "DEVELOPMENT_ONLY", "lockbox_used": False,
            "evaluated_markets": len(labels), "confidence_gate": .69,
            "folds": reports,
            "pooled": {name: _metrics(np.asarray(labels), np.asarray(p))
                       for name, p in pooled.items()}}


def load_development(root: Path):
    """Read a conservative historical subset without requiring a new lockbox."""
    import pyarrow.parquet as pq
    from .training import (
        _verified_dataset_metadata, _metadata_groups, _previous_lockbox_end_ts_ns,
        _table_to_rows, _group, TrainingError,
    )
    from .leakage import audit_dataset_rows

    dataset_path, _, _, names, hashes = _verified_dataset_metadata(root)
    ordered = _metadata_groups(dataset_path)
    previous_end = _previous_lockbox_end_ts_ns(root)
    historical = ordered if previous_end is None else [
        group for group in ordered if group[2] <= previous_end
    ]
    # Preserve a conservative trailing 20% of the historical cohort as well
    # as every group newer than the last consumed lockbox.
    reserved = 2 * max(2, len(historical) // 10)
    development = historical[:-reserved]
    if len(development) < 600:
        raise TrainingError("insufficient historical development markets for Platonic research")
    cutoff = max(group[2] for group in development)
    allowed = {group[0] for group in development}
    if any(group[1] <= cutoff for group in ordered if group[0] not in allowed):
        raise TrainingError("overlapping market groups at research boundary")
    schema = pq.read_schema(dataset_path)
    columns = ["market_ticker", "market_date", "split_group_id",
               "checkpoint_ts_ns", "label_yes", *names]
    columns.extend(n for n in schema.names if n.startswith("source_ts__"))
    table = pq.read_table(dataset_path, columns=columns, filters=[
        ("checkpoint_ts_ns", "<=", cutoff),
        ("seconds_remaining", "=", 480.0)])
    rows = sorted((row for row in _table_to_rows(table, names) if _group(row) in allowed),
                  key=lambda row: row.checkpoint_ts_ns)
    if not rows or not audit_dataset_rows(rows).passed:
        raise ValueError("development data failed leakage audit")
    if len({_group(row) for row in rows}) != len(rows) or any(
        b.checkpoint_ts_ns <= a.checkpoint_ts_ns for a, b in zip(rows, rows[1:])):
        raise ValueError("development markets must be unique and chronological")
    momentum = ("btc_return_", "btc_normalized_distance", "btc_taker_buy_imbalance_")
    volatility = ("btc_realized_vol_", "btc_base_volume_", "btc_normalized_distance")
    market = ("kalshi_", "btc_normalized_distance")
    groups = {key: [i for i, name in enumerate(names) if name.startswith(prefixes)]
              for key, prefixes in (("momentum", momentum), ("volatility", volatility),
                                    ("market", market))}
    x = np.asarray([[row.features[name] for name in names] for row in rows])
    y = np.asarray([row.label_yes for row in rows])
    return x, y, groups, hashes["derived/features.parquet"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None)
    args = parser.parse_args()
    if args.root is None:
        from .config import BootstrapSettings
        args.root = BootstrapSettings().bootstrap_dir
    x, y, groups, digest = load_development(args.root)
    report = run_experiment(x, y, groups)
    report.update(dataset_sha256=digest, checkpoint_seconds=480,
                  development_markets=len(y), incumbent_compared=False,
                  promotion_allowed=False)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
