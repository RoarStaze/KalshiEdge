"""BTC15M V3: tree-first, development-only residual and risk experiments."""
from __future__ import annotations

import argparse
import json
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .platonic import fit_key, research_folds, _logit, _sigmoid, _metrics, load_development
from .platonic_v2 import _paired_inputs, matched_coverage, paired_block_delta


def split_fusion(indices):
    """Reserve earlier anchors and a separate later residual fitting block."""
    indices = np.asarray(indices)
    if indices.ndim != 1 or len(indices) < 48 or np.any(np.diff(indices) <= 0):
        raise ValueError("need at least 48 chronological fusion rows")
    boundary = len(indices)//2
    return indices[:boundary-2], indices[boundary+2:]


def _matrix(features, n):
    x = np.asarray(features, dtype=float)
    if x.ndim != 2 or x.shape[0] != n or not x.shape[1] or not np.isfinite(x).all():
        raise ValueError("invalid correction features")
    return x


@dataclass(frozen=True)
class OffsetCorrection:
    scaler: object
    weights: np.ndarray
    intercept: float
    converged: bool
    limit: float = .75

    @classmethod
    def fit(cls, baseline, features, labels):
        """Learn a penalized log-odds offset on unseen base-model predictions."""
        from scipy.optimize import minimize
        from sklearn.preprocessing import StandardScaler

        y, p, _ = _paired_inputs(labels, baseline)
        x = _matrix(features, len(y))
        scaler = StandardScaler().fit(x)
        z = np.clip(scaler.transform(x), -8., 8.)
        offset = _logit(p)
        penalty = .1

        def objective(theta):
            logits = offset + z @ theta[:-1] + theta[-1]
            loss = np.mean(np.logaddexp(0., logits)-y*logits) + .5*penalty*np.dot(theta, theta)
            error = _sigmoid(logits)-y
            grad = np.r_[z.T @ error / len(y), error.mean()] + penalty*theta
            return loss, grad

        result = minimize(objective, np.zeros(z.shape[1]+1), jac=True,
                          method="L-BFGS-B", options={"maxiter": 250})
        if not result.success or not np.isfinite(result.x).all():
            # Fail neutral: never use an unverified optimization result.
            return cls(scaler, np.zeros(z.shape[1]), 0., False)
        return cls(scaler, result.x[:-1], float(result.x[-1]), True)

    def predict(self, baseline, features):
        p = np.asarray(baseline, dtype=float)
        if p.ndim != 1 or not np.isfinite(p).all() or np.any((p < 0) | (p > 1)):
            raise ValueError("invalid baseline probabilities")
        z = np.clip(self.scaler.transform(_matrix(features, len(p))), -8., 8.)
        delta = np.clip(z @ self.weights + self.intercept, -self.limit, self.limit)
        return _sigmoid(_logit(p)+delta)


def ranked_accuracy(y, p, risk, coverage):
    """Descriptive lowest predicted error ranking, fixed baseline directions."""
    y, p, risk = _paired_inputs(y, p, risk)
    if not 0 < coverage <= 1:
        raise ValueError("invalid coverage")
    count = max(1, int(np.floor(len(y)*coverage)))
    chosen = np.argsort(risk, kind="stable")[:count]
    return {"selected": count, "coverage": count/len(y),
            "accuracy": float(np.mean((p[chosen] >= .5) == y[chosen]))}


def _probability_head(x, y):
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    if len(np.unique(y)) < 2:
        return None
    return make_pipeline(StandardScaler(), LogisticRegression(C=.1, max_iter=500)).fit(x, y)


def _head_probability(head, x, fallback):
    if head is None:
        return np.full(len(x), fallback)
    return head.predict_proba(x)[:, 1]


def run_experiment(x, y, groups, *, max_iter=300, seeds=(73115, 73116), threads=4):
    from threadpoolctl import threadpool_limits
    if threads < 1:
        raise ValueError("threads must be positive")
    with threadpool_limits(limits=threads):
        return _run(x, y, groups, max_iter=max_iter, seeds=seeds, threads=threads)


def _run(x, y, groups, *, max_iter, seeds, threads):
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.exceptions import ConvergenceWarning
    from sklearn.neural_network import MLPClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    from xgboost import XGBClassifier

    x, y = np.asarray(x, dtype=float), np.asarray(y)
    _matrix(x, len(y))
    if y.shape != (len(x),) or not np.isin(y, [0, 1]).all():
        raise ValueError("invalid binary outcomes")
    if max_iter < 1 or len(seeds) < 2 or len(set(seeds)) != len(seeds):
        raise ValueError("need positive iterations and distinct seeds")
    if set(groups) != {"momentum", "volatility", "market"}:
        raise ValueError("three specialist groups required")
    for cols in groups.values():
        if not len(cols) or min(cols) < 0 or max(cols) >= x.shape[1]:
            raise ValueError("invalid specialist columns")
    names = ("hist_tree", "xgb_tree", "tree_blend", "tree_residual",
             "probability_residual", "raw_latent_residual", "aligned_latent_residual")
    pooled = {name: [] for name in names}
    labels, reports, raw_blend, risks = [], [], [], []
    for fold, (enc, fusion, cal, val) in enumerate(research_folds(len(y))):
        anchors, residual = split_fusion(fusion)
        if any(len(np.unique(y[idx])) != 2 for idx in (enc, residual, cal)):
            raise ValueError("training stage lacks both outcomes")
        hist = HistGradientBoostingClassifier(max_iter=160, max_leaf_nodes=15,
                 min_samples_leaf=30, l2_regularization=2., early_stopping=False,
                 random_state=seeds[0]).fit(x[enc], y[enc])
        xgb = XGBClassifier(n_estimators=160, max_depth=3, learning_rate=.05,
                 min_child_weight=10, reg_lambda=5., subsample=.9, colsample_bytree=.9,
                 tree_method="hist", n_jobs=threads, random_state=seeds[0],
                 eval_metric="logloss").fit(x[enc], y[enc])
        fitted, optimizer = [], []
        for seed in seeds:
            models = []
            for i, name in enumerate(("momentum", "volatility", "market")):
                cols = groups[name]
                scaler = StandardScaler().fit(x[enc][:, cols])
                model = MLPClassifier(hidden_layer_sizes=(16,), activation="tanh",
                         alpha=.01, max_iter=max_iter, random_state=seed+i+1)
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always", ConvergenceWarning)
                    model.fit(scaler.transform(x[enc][:, cols]), y[enc])
                optimizer.append({"seed": seed, "specialist": name,
                                  "iterations": int(model.n_iter_),
                                  "convergence_warning": any(issubclass(w.category, ConvergenceWarning) for w in caught)})
                models.append((scaler, model, cols))
            fitted.append(models)

        def hidden(models, idx):
            return [np.tanh(scaler.transform(x[idx][:, cols]) @ model.coefs_[0]
                            + model.intercepts_[0]) for scaler, model, cols in models]

        keys = []
        for models in fitted:
            h = hidden(models, anchors)
            keys.append([fit_key(donor, h[0]) for donor in h[1:]])

        def representations(idx):
            a = hist.predict_proba(x[idx])[:, 1]
            b = xgb.predict_proba(x[idx])[:, 1].astype(float)
            base = (a+b)/2
            tree_features = np.column_stack([x[idx], _logit(a), _logit(b), np.abs(a-b)])
            probs, raw, aligned = [], [], []
            for models, pair in zip(fitted, keys):
                hs = hidden(models, idx)
                mapped = [hs[0]] + [key.transform(h) for key, h in zip(pair, hs[1:])]
                ps = np.column_stack([_sigmoid((h @ model.coefs_[1]+model.intercepts_[1]).ravel())
                                      for h, (_, model, _) in zip(hs, models)])
                probs.append(ps)
                for stack, target in ((hs, raw), (mapped, aligned)):
                    mean = np.mean(stack, axis=0)
                    target.append(np.column_stack([mean, *[np.linalg.norm(h-mean, axis=1) for h in stack]]))
            ps = np.concatenate(probs, axis=1)
            probability_features = np.column_stack([tree_features, _logit(ps), ps.std(axis=1),
                                                   np.abs(base-ps.mean(axis=1))])
            return a, b, base, {
                "tree_residual": tree_features,
                "probability_residual": probability_features,
                "raw_latent_residual": np.column_stack([probability_features, *raw]),
                "aligned_latent_residual": np.column_stack([probability_features, *aligned]),
            }

        _, _, base, matrices = representations(residual)
        heads = {name: OffsetCorrection.fit(base, matrix, y[residual])
                 for name, matrix in matrices.items()}
        # Error target is failure of the frozen RAW tree blend direction, not a
        # claim that a market is intrinsically a coin flip.
        residual_error = ((base >= .5) != y[residual]).astype(int)
        risk_head = _probability_head(matrices["aligned_latent_residual"], residual_error)
        prior_risk = float(residual_error.mean())

        def scores(idx):
            a, b, p, m = representations(idx)
            result = {name: heads[name].predict(p, matrix) for name, matrix in m.items()}
            result.update(hist_tree=a, xgb_tree=b, tree_blend=p)
            risk = _head_probability(risk_head, m["aligned_latent_residual"], prior_risk)
            return result, p, risk

        cal_scores, cal_base, cal_risk = scores(cal)
        val_scores, val_base, val_risk = scores(val)
        metrics = {}
        for name in names:
            calibrator = LogisticRegression(max_iter=500).fit(
                _logit(cal_scores[name]).reshape(-1, 1), y[cal])
            p = calibrator.predict_proba(_logit(val_scores[name]).reshape(-1, 1))[:, 1]
            pooled[name].extend(p)
            metrics[name] = _metrics(y[val], p)
        cal_error = ((cal_base >= .5) != y[cal]).astype(int)
        risk_calibrator = _probability_head(_logit(cal_risk).reshape(-1, 1), cal_error)
        risks.extend(_head_probability(risk_calibrator, _logit(val_risk).reshape(-1, 1),
                                      float(cal_error.mean())))
        raw_blend.extend(val_base)
        labels.extend(y[val])
        reports.append({"fold": fold+1, "encoder": len(enc), "anchors": len(anchors),
                        "residual": len(residual), "calibration": len(cal), "validation": len(val),
                        "optimizer": optimizer,
                        "offset_converged": {name: head.converged for name, head in heads.items()},
                        "metrics": metrics})
    labels, raw_blend, risks = map(np.asarray, (labels, raw_blend, risks))
    pooled = {name: np.asarray(p) for name, p in pooled.items()}
    error = ((raw_blend >= .5) != labels).astype(int)
    coverage = (.25, .40, .60)
    return {"status": "DEVELOPMENT_ONLY", "lockbox_used": False, "promotion_allowed": False,
            "incumbent_compared": False, "evaluated_markets": len(labels),
            "confidence_gate": .69, "seeds": list(seeds), "max_iter": max_iter, "folds": reports,
            "pooled": {name: _metrics(labels, p) for name, p in pooled.items()},
            "matched_coverage": {name: {f"{c:.2f}": matched_coverage(labels, p, c) for c in coverage}
                                 for name, p in pooled.items()},
            "paired_vs_tree_blend": {name: paired_block_delta(labels, p, pooled["tree_blend"])
                                     for name, p in pooled.items()},
            "paired_alignment_ablation": paired_block_delta(labels, pooled["aligned_latent_residual"],
                                                            pooled["raw_latent_residual"]),
            "paired_latent_increment": paired_block_delta(labels, pooled["aligned_latent_residual"],
                                                         pooled["probability_residual"]),
            "risk": {"target": "raw_tree_blend_direction_error", "metrics": _metrics(error, risks),
                     "matched_coverage": {f"{c:.2f}": ranked_accuracy(labels, raw_blend, risks, c)
                                          for c in coverage},
                     "confidence_control": {f"{c:.2f}": matched_coverage(labels, raw_blend, c)
                                            for c in coverage}}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument("--max-iter", type=int, default=300)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    if args.root is None:
        from .config import BootstrapSettings
        args.root = BootstrapSettings().bootstrap_dir
    x, y, groups, digest = load_development(args.root)
    report = run_experiment(x, y, groups, max_iter=args.max_iter, threads=args.threads)
    report.update(dataset_sha256=digest, checkpoint_seconds=480, development_markets=len(y))
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
