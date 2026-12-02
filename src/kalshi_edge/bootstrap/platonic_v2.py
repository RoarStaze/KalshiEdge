"""BTC15M Platonic V2: historical research only, no promotion or trading."""
from __future__ import annotations

import argparse
import json
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .platonic import Key, fit_key, research_folds, _logit, _sigmoid, _metrics, load_development


@dataclass(frozen=True)
class RegimeKeys:
    thresholds: np.ndarray
    global_key: Key
    local_keys: tuple[Key, Key, Key]
    counts: tuple[int, int, int]
    local_used: tuple[bool, bool, bool]

    @classmethod
    def fit(cls, donor, recipient, volatility):
        x, y, v = (np.asarray(a, dtype=float) for a in (donor, recipient, volatility))
        if x.ndim != 2 or x.shape != y.shape or v.shape != (len(x),) or not np.isfinite(v).all():
            raise ValueError("invalid regime anchor pairs")
        global_key = fit_key(x, y)
        thresholds = np.quantile(v, [1/3, 2/3])
        regimes = np.searchsorted(thresholds, v, side="right")
        keys, counts, used = [], [], []
        for regime in range(3):
            mask = regimes == regime
            count = int(mask.sum())
            # Small or degenerate local anchors cannot justify a separate key.
            key = global_key
            local = False
            if count >= max(48, 4*x.shape[1]) and thresholds[0] < thresholds[1]:
                try:
                    key = fit_key(x[mask], y[mask])
                    local = True
                except ValueError:
                    pass
            keys.append(key)
            counts.append(count)
            used.append(local)
        return cls(thresholds, global_key, tuple(keys), tuple(counts), tuple(used))

    def transform(self, donor, volatility):
        x, v = np.asarray(donor, dtype=float), np.asarray(volatility, dtype=float)
        if x.ndim != 2 or v.shape != (len(x),) or not np.isfinite(v).all():
            raise ValueError("invalid regime input")
        out = self.global_key.transform(x)
        regimes = np.searchsorted(self.thresholds, v, side="right")
        for regime, key in enumerate(self.local_keys):
            mask = regimes == regime
            if self.local_used[regime] and mask.any():
                out[mask] = key.transform(x[mask])
        return out


def _paired_inputs(y, p, q=None):
    y, p = np.asarray(y), np.asarray(p, dtype=float)
    if y.ndim != 1 or not len(y) or p.shape != y.shape or not np.isin(y, [0, 1]).all():
        raise ValueError("invalid paired binary observations")
    if not np.isfinite(p).all() or np.any((p < 0) | (p > 1)):
        raise ValueError("invalid probabilities")
    if q is not None:
        q = np.asarray(q, dtype=float)
        if q.shape != y.shape or not np.isfinite(q).all() or np.any((q < 0) | (q > 1)):
            raise ValueError("invalid reference probabilities")
    return y, p, q


def matched_coverage(y, p, coverage):
    """Descriptive exact top-k confidence comparison; not a deployable cutoff."""
    y, p, _ = _paired_inputs(y, p)
    if not 0 < coverage <= 1:
        raise ValueError("coverage must be in (0,1]")
    count = max(1, int(np.floor(len(y)*coverage)))
    order = np.argsort(-np.maximum(p, 1-p), kind="stable")[:count]
    return {"selected": count, "coverage": count/len(y),
            "accuracy": float(np.mean((p[order] >= .5) == y[order]))}


def paired_block_delta(y, p, q, *, block=96, resamples=600, seed=73115):
    """Paired Brier gain vs q; consecutive-market block bootstrap, descriptive."""
    y, p, q = _paired_inputs(y, p, q)
    if block < 1 or resamples < 1:
        raise ValueError("positive block and resample counts required")
    delta = (q-y)**2 - (p-y)**2
    chunks = [delta[i:i+block] for i in range(0, len(delta), block)]
    sums = np.array([c.sum() for c in chunks])
    sizes = np.array([len(c) for c in chunks])
    result = {"brier_gain": float(delta.mean()), "block_markets": block,
              "blocks": len(chunks), "resamples": resamples}
    if len(chunks) < 2:
        return dict(result, ci_low=None, ci_high=None)
    rng = np.random.default_rng(seed)
    draw = rng.integers(0, len(chunks), size=(resamples, len(chunks)))
    scores = sums[draw].sum(axis=1)/sizes[draw].sum(axis=1)
    low, high = np.quantile(scores, [.025, .975])
    return dict(result, ci_low=float(low), ci_high=float(high))


def run_experiment(x, y, groups, *, volatility_col, seed=73115, max_iter=300):
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.exceptions import ConvergenceWarning
    from sklearn.linear_model import LogisticRegression
    from sklearn.neural_network import MLPClassifier
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    x, y = np.asarray(x, dtype=float), np.asarray(y)
    if x.ndim != 2 or y.shape != (len(x),) or not np.isfinite(x).all() or not np.isin(y, [0, 1]).all():
        raise ValueError("invalid input")
    if not 0 <= volatility_col < x.shape[1] or max_iter < 1:
        raise ValueError("invalid volatility column or training budget")
    if set(groups) != {"momentum", "volatility", "market"}:
        raise ValueError("three specialist feature groups required")
    for cols in groups.values():
        if not len(cols) or min(cols) < 0 or max(cols) >= x.shape[1]:
            raise ValueError("invalid specialist columns")
    v = x[:, volatility_col]
    names = ("probability_ensemble", "aligned_mean", "adaptive_probability",
             "global_hybrid", "regime_hybrid", "regime_unaligned_hybrid", "tree_refit")
    pooled = {name: [] for name in names}
    labels, reports = [], []
    for fold, (enc, fusion, cal, val) in enumerate(research_folds(len(y))):
        if any(len(np.unique(y[idx])) != 2 for idx in (enc, fusion, cal)):
            raise ValueError("training stage lacks both outcome classes")
        specialists, optimizer = [], []
        for i, name in enumerate(("momentum", "volatility", "market")):
            cols = groups[name]
            scaler = StandardScaler().fit(x[enc][:, cols])
            model = MLPClassifier(hidden_layer_sizes=(16,), activation="tanh",
                                  alpha=.01, max_iter=max_iter, random_state=seed+i+1)
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", ConvergenceWarning)
                model.fit(scaler.transform(x[enc][:, cols]), y[enc])
            optimizer.append({"specialist": name, "iterations": int(model.n_iter_),
                              "convergence_warning": any(issubclass(w.category, ConvergenceWarning) for w in caught)})
            specialists.append((scaler, model, cols))
        tree = HistGradientBoostingClassifier(max_iter=160, max_leaf_nodes=15,
                  min_samples_leaf=30, l2_regularization=2., early_stopping=False,
                  random_state=seed).fit(x[enc], y[enc])

        def hidden(idx):
            return [np.tanh(scaler.transform(x[idx][:, cols]) @ model.coefs_[0]
                       + model.intercepts_[0]) for scaler, model, cols in specialists]

        anchors = hidden(fusion)
        keys = [RegimeKeys.fit(h, anchors[0], v[fusion]) for h in anchors[1:]]
        thresholds = keys[0].thresholds

        def features(idx):
            hs = hidden(idx)
            global_h = [hs[0]] + [key.global_key.transform(h) for key, h in zip(keys, hs[1:])]
            local_h = [hs[0]] + [key.transform(h, v[idx]) for key, h in zip(keys, hs[1:])]
            probs = np.column_stack([_sigmoid((h @ model.coefs_[1] + model.intercepts_[1]).ravel())
                                    for h, (_, model, _) in zip(hs, specialists)])
            logits = _logit(probs)
            regimes = np.eye(3)[np.searchsorted(thresholds, v[idx], side="right")]
            # Per-regime interactions allow adaptive specialist weights.
            base = np.column_stack([logits, probs.std(axis=1), regimes,
                                    (logits[:, :, None]*regimes[:, None, :]).reshape(len(idx), -1)])
            def hybrid(representations):
                mean = np.mean(representations, axis=0)
                disagreement = np.column_stack([np.linalg.norm(h-mean, axis=1)
                                                for h in representations])
                return np.column_stack([base, mean, disagreement])
            return probs.mean(axis=1), {
                "aligned_mean": np.mean(global_h, axis=0),
                "adaptive_probability": base,
                "global_hybrid": hybrid(global_h),
                "regime_hybrid": hybrid(local_h),
                "regime_unaligned_hybrid": hybrid(hs),
            }

        _, fusion_features = features(fusion)
        heads = {name: make_pipeline(StandardScaler(), LogisticRegression(C=.1, max_iter=1000))
                 .fit(matrix, y[fusion]) for name, matrix in fusion_features.items()}
        def scores(idx):
            ensemble, matrices = features(idx)
            result = {name: heads[name].predict_proba(matrix)[:, 1]
                      for name, matrix in matrices.items()}
            result.update(probability_ensemble=ensemble,
                          tree_refit=tree.predict_proba(x[idx])[:, 1])
            return result

        calibration, validation = scores(cal), scores(val)
        results = {}
        for name in names:
            calibrator = LogisticRegression(max_iter=500).fit(
                _logit(calibration[name]).reshape(-1, 1), y[cal])
            p = calibrator.predict_proba(_logit(validation[name]).reshape(-1, 1))[:, 1]
            pooled[name].extend(p)
            results[name] = _metrics(y[val], p)
        labels.extend(y[val])
        reports.append({"fold": fold+1, "encoder": len(enc), "fusion": len(fusion),
                        "calibration": len(cal), "validation": len(val),
                        "optimizer": optimizer, "regime_thresholds": thresholds.tolist(),
                        "anchor_counts": [k.counts for k in keys],
                        "local_keys_used": [k.local_used for k in keys],
                        "metrics": results})
    labels = np.asarray(labels)
    pooled = {name: np.asarray(p) for name, p in pooled.items()}
    return {"status": "DEVELOPMENT_ONLY", "lockbox_used": False,
            "promotion_allowed": False, "incumbent_compared": False,
            "evaluated_markets": len(labels), "confidence_gate": .69,
            "max_iter": max_iter, "folds": reports,
            "pooled": {name: _metrics(labels, p) for name, p in pooled.items()},
            "matched_coverage": {name: {f"{c:.2f}": matched_coverage(labels, p, c)
                                        for c in (.25, .40, .60)} for name, p in pooled.items()},
            "paired_vs_ensemble": {name: paired_block_delta(labels, p, pooled["probability_ensemble"], seed=seed)
                                    for name, p in pooled.items()},
            "paired_alignment_ablation": paired_block_delta(
                labels, pooled["regime_hybrid"], pooled["regime_unaligned_hybrid"], seed=seed),
            "paired_regime_ablation": paired_block_delta(
                labels, pooled["regime_hybrid"], pooled["global_hybrid"], seed=seed)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument("--max-iter", type=int, default=300)
    args = parser.parse_args()
    if args.root is None:
        from .config import BootstrapSettings
        args.root = BootstrapSettings().bootstrap_dir
    x, y, groups, digest = load_development(args.root)
    from .training import _dataset_paths, _read_json
    _, manifest_path, _ = _dataset_paths(args.root)
    manifest = _read_json(manifest_path)
    names = manifest["metadata"]["feature_names"]
    if manifest["sha256"] != digest or len(names) != x.shape[1] or "btc_realized_vol_60s" not in names:
        raise ValueError("incompatible verified manifest or missing 60-second volatility")
    report = run_experiment(x, y, groups, volatility_col=names.index("btc_realized_vol_60s"),
                            max_iter=args.max_iter)
    report.update(dataset_sha256=digest, checkpoint_seconds=480, development_markets=len(y),
                  volatility_feature="btc_realized_vol_60s")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
