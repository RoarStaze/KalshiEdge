"""Development-only BTC15M XGBoost optimization (V4)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .platonic import load_development, research_folds, _logit, _metrics
from .platonic_v2 import _paired_inputs, matched_coverage, paired_block_delta


def split_calibration(indices):
    idx = np.asarray(indices)
    if idx.ndim != 1 or len(idx) < 48 or np.any(np.diff(idx) <= 0):
        raise ValueError("at least 48 chronological calibration rows required")
    m = len(idx)//2
    return idx[:m-2], idx[m+2:]


def exclusive_ablation(groups, name, width):
    """Remove only features unique to the named group; preserve overlaps."""
    other = set().union(*(set(v) for k, v in groups.items() if k != name))
    excluded = set(groups[name])-other
    return [i for i in range(width) if i not in excluded]


def _wilson(k, n):
    if n == 0:
        return None
    z = 1.959963984540054
    p = k/n
    return float((p+z*z/(2*n)-z*np.sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n))


def gate_metrics(y, p, threshold):
    y, p, _ = _paired_inputs(y, p)
    if threshold is not None and not .5 <= threshold <= 1:
        raise ValueError("invalid confidence threshold")
    selected = np.zeros(len(y), dtype=bool) if threshold is None else np.maximum(p, 1-p) >= threshold
    n = int(selected.sum())
    k = int(np.sum(((p >= .5) == y) & selected))
    return {"threshold": threshold, "qualified": n, "correct": k,
            "coverage": n/len(y), "accuracy": k/n if n else None,
            "wilson_lower": _wilson(k, n)}


def choose_gate(y, p, *, target=.90, minimum=50):
    """Select most coverage satisfying an exploratory calibration reliability screen."""
    if not .5 < target < 1 or minimum < 1:
        raise ValueError("invalid reliability screen")
    eligible = []
    for threshold in (.69,.72,.75,.78,.80,.82,.84,.86,.88,.90,.92,.94,.95):
        m = gate_metrics(y, p, threshold)
        if m["qualified"] >= minimum and m["wilson_lower"] >= target:
            eligible.append(m)
    return max(eligible, key=lambda m: (m["qualified"], -m["threshold"])) if eligible else gate_metrics(y,p,None)


def _configurations(rounds):
    return [
        ("v3", dict(n_estimators=rounds,max_depth=3,learning_rate=.05,min_child_weight=10,reg_lambda=5.,subsample=.9,colsample_bytree=.9)),
        ("shallow", dict(n_estimators=rounds,max_depth=2,learning_rate=.06,min_child_weight=10,reg_lambda=8.,subsample=.9,colsample_bytree=.9)),
        ("deep_regularized", dict(n_estimators=rounds,max_depth=4,learning_rate=.035,min_child_weight=20,reg_lambda=12.,subsample=.85,colsample_bytree=.85)),
        ("slow", dict(n_estimators=int(rounds*1.5),max_depth=3,learning_rate=.03,min_child_weight=15,reg_lambda=8.,subsample=.85,colsample_bytree=.85)),
        ("strong_shrinkage", dict(n_estimators=rounds,max_depth=3,learning_rate=.05,min_child_weight=30,reg_lambda=20.,reg_alpha=1.,subsample=.9,colsample_bytree=.8)),
    ]


def run_experiment(x, y, groups, *, volatility_col, threads=4, rounds=160, seed=73115):
    from threadpoolctl import threadpool_limits
    if threads < 1 or rounds < 1:
        raise ValueError("positive thread count and rounds required")
    with threadpool_limits(limits=threads):
        return _run(x,y,groups,volatility_col=volatility_col,threads=threads,rounds=rounds,seed=seed)


def _run(x,y,groups,*,volatility_col,threads,rounds,seed):
    from xgboost import XGBClassifier
    from sklearn.linear_model import LogisticRegression

    x, y = np.asarray(x,dtype=float), np.asarray(y)
    if x.ndim != 2 or y.shape != (len(x),) or not np.isfinite(x).all() or not np.isin(y,[0,1]).all():
        raise ValueError("invalid matrix or outcomes")
    if not 0 <= volatility_col < x.shape[1] or set(groups) != {"momentum","volatility","market"}:
        raise ValueError("invalid feature groups or volatility column")
    for cols in groups.values():
        if not len(cols) or min(cols)<0 or max(cols)>=x.shape[1]:
            raise ValueError("invalid group indices")
    v = x[:,volatility_col]
    names = ("v3_baseline","tuned_xgb","seed_ensemble","regime_blend","drop_momentum","drop_volatility","drop_market")
    pooled = {name:[] for name in names}
    selections = {name:[] for name in names}
    labels, reports = [], []
    configs = _configurations(rounds)
    all_cols = list(range(x.shape[1]))

    def fit(config, idx, cols, rng):
        return XGBClassifier(**config,tree_method="hist",n_jobs=threads,random_state=rng,eval_metric="logloss").fit(x[idx][:,cols],y[idx])

    def predict(model, idx, cols):
        return model.predict_proba(x[idx][:,cols])[:,1].astype(float)

    for fold,(enc,tune,cal,val) in enumerate(research_folds(len(y))):
        calibrate, gate = split_calibration(cal)
        if any(len(np.unique(y[idx]))!=2 for idx in (enc,tune,calibrate)):
            raise ValueError("training stage requires both labels")
        models, trials = {}, []
        # Tune only on the earlier tuning window; validation never selects a parameter.
        for name, config in configs:
            model = fit(config,enc,all_cols,seed)
            models[name] = model
            p = predict(model,tune,all_cols)
            m = _metrics(y[tune],p)
            trials.append({"name":name,"parameters":config,"brier":m["brier"],
                           "accuracy":m["accuracy"],"matched_40_accuracy":matched_coverage(y[tune],p,.4)["accuracy"]})
        chosen = min(trials,key=lambda m:(m["brier"],-m["matched_40_accuracy"],m["name"]))
        best = models[chosen["name"]]
        cfg = chosen["parameters"]
        seeds = [best, fit(cfg,enc,all_cols,seed+1),fit(cfg,enc,all_cols,seed+2)]
        bounds = np.quantile(v[enc],[1/3,2/3])
        regime = np.searchsorted(bounds,v,side="right")
        specialists = {}
        for k in range(3):
            idx = enc[regime[enc]==k]
            if bounds[0]<bounds[1] and len(idx)>=300 and len(np.unique(y[idx]))==2:
                specialists[k] = fit(cfg,idx,all_cols,seed)
        ablations = {}
        for group in sorted(groups):
            cols = exclusive_ablation(groups,group,x.shape[1])
            if not cols:
                raise ValueError("ablation would remove all features")
            ablations["drop_"+group] = (fit(cfg,enc,cols,seed) if cols!=all_cols else best,cols)

        def scores(idx):
            tuned = predict(best,idx,all_cols)
            result = {"v3_baseline":predict(models["v3"],idx,all_cols),"tuned_xgb":tuned,
                      "seed_ensemble":np.mean([predict(m,idx,all_cols) for m in seeds],axis=0)}
            mixed = tuned.copy()
            for k, model in specialists.items():
                mask = regime[idx]==k
                if mask.any():
                    mixed[mask] = .75*tuned[mask]+.25*predict(model,idx[mask],all_cols)
            result["regime_blend"] = mixed
            for name,(model,cols) in ablations.items():
                result[name] = predict(model,idx,cols)
            return result

        cal_scores, gate_scores, val_scores = scores(calibrate), scores(gate), scores(val)
        metrics, gates = {}, {}
        for name in names:
            model = LogisticRegression(max_iter=500).fit(_logit(cal_scores[name]).reshape(-1,1),y[calibrate])
            p_gate = model.predict_proba(_logit(gate_scores[name]).reshape(-1,1))[:,1]
            p_val = model.predict_proba(_logit(val_scores[name]).reshape(-1,1))[:,1]
            chosen_gate = choose_gate(y[gate],p_gate)
            threshold = chosen_gate["threshold"]
            m = gate_metrics(y[val],p_val,threshold)
            gates[name] = {"selection":chosen_gate,"validation":m}
            pooled[name].extend(p_val)
            selections[name].extend(np.zeros(len(val),dtype=bool) if threshold is None else np.maximum(p_val,1-p_val)>=threshold)
            metrics[name] = _metrics(y[val],p_val)
        labels.extend(y[val])
        importance = best.get_booster().get_score(importance_type="gain")
        reports.append({"fold":fold+1,"encoder":len(enc),"tune":len(tune),"calibration":len(calibrate),
                        "gate_selection":len(gate),"validation":len(val),"chosen":chosen["name"],
                        "parameter_trials":trials,"volatility_bounds":bounds.tolist(),
                        "regime_specialists":sorted(specialists),"metrics":metrics,"gates":gates,
                        "feature_gain":{str(k):float(v) for k,v in importance.items()},
                        "ablation_removed":{name:sorted(set(all_cols)-set(cols)) for name,(_,cols) in ablations.items()}})
    labels = np.asarray(labels)
    pooled = {name:np.asarray(p) for name,p in pooled.items()}
    frozen = {}
    for name,p in pooled.items():
        mask = np.asarray(selections[name],dtype=bool)
        n = int(mask.sum())
        k = int(np.sum(((p>=.5)==labels)&mask))
        frozen[name] = {"qualified":n,"correct":k,"coverage":n/len(labels),"accuracy":k/n if n else None}
    return {"status":"DEVELOPMENT_ONLY","lockbox_used":False,"promotion_allowed":False,
            "incumbent_compared":False,"evaluated_markets":len(labels),"confidence_gate":.69,
            "rounds":rounds,"threads":threads,"folds":reports,
            "pooled":{name:_metrics(labels,p) for name,p in pooled.items()},
            "matched_coverage":{name:{f"{c:.2f}":matched_coverage(labels,p,c) for c in (.25,.40,.60)} for name,p in pooled.items()},
            "frozen_gate":frozen,
            "paired_vs_v3_refit":{name:paired_block_delta(labels,p,pooled["v3_baseline"]) for name,p in pooled.items()},
            "paired_vs_tuned":{name:paired_block_delta(labels,p,pooled["tuned_xgb"]) for name,p in pooled.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=None)
    parser.add_argument("--threads",type=int,default=4)
    parser.add_argument("--rounds",type=int,default=160)
    args = parser.parse_args()
    if args.root is None:
        from .config import BootstrapSettings
        args.root = BootstrapSettings().bootstrap_dir
    x,y,groups,digest = load_development(args.root)
    from .training import _dataset_paths,_read_json
    _,manifest_path,_ = _dataset_paths(args.root)
    manifest = _read_json(manifest_path)
    names = manifest["metadata"]["feature_names"]
    if manifest["sha256"]!=digest or len(names)!=x.shape[1] or "btc_realized_vol_60s" not in names:
        raise ValueError("incompatible verified feature manifest")
    report = run_experiment(x,y,groups,volatility_col=names.index("btc_realized_vol_60s"),threads=args.threads,rounds=args.rounds)
    for fold in report["folds"]:
        fold["feature_gain"] = {names[int(k[1:])]:v for k,v in fold["feature_gain"].items()}
        fold["ablation_removed"] = {k:[names[i] for i in cols] for k,cols in fold["ablation_removed"].items()}
    report.update(dataset_sha256=digest,checkpoint_seconds=480,development_markets=len(y))
    print(json.dumps(report,indent=2,allow_nan=False))


if __name__=="__main__":
    main()
