"""V10: missing-target-aware official settlement distribution research."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from . import xgb_v9 as v9
from .platonic import _logit,_metrics,research_folds
from .xgb_v4 import split_calibration,choose_gate,gate_metrics
from .xgb_v8 import _summaries

THRESHOLDS=np.array([-3.,-2.,-1.,-.5,0.,.5,1.,2.,3.])
MIN_CONTINUOUS_COVERAGE=.70


def build_threshold_training(x,y,target,z,*,auxiliary_weight=.5):
    """One true binary event per market, auxiliary CDF labels only if verified.

    Each observed continuous target has a fixed total auxiliary weight; the
    missing-target indicator and realized price never become input features.
    """
    x=np.asarray(x,dtype=float)
    y,target,z=(np.asarray(a,dtype=float) for a in (y,target,z))
    if (x.ndim!=2 or any(a.shape!=(len(x),) for a in (y,target,z))
        or not np.isfinite(x).all() or not np.isfinite(z).all()
        or not np.isin(y,[0,1]).all() or np.isinf(target).any()
        or not np.isfinite(auxiliary_weight) or auxiliary_weight<0):
        raise ValueError("invalid threshold training inputs")
    actual=np.column_stack((x,z))
    good=np.isfinite(target)
    k=len(THRESHOLDS)
    aux=np.column_stack((np.repeat(x[good],k,axis=0),np.tile(THRESHOLDS,int(good.sum()))))
    labels=(np.repeat(target[good],k)>aux[:,-1]).astype(int)
    return (np.vstack((actual,aux)),np.concatenate((y.astype(int),labels)),
            np.concatenate((np.ones(len(x)),np.full(len(aux),auxiliary_weight/k))))


def _joint_probability(model,x,z):
    return model.predict_proba(np.column_stack((x,z)))[:,1].astype(float)


def _fit(x,y,price,names,enc,cal,gate,*,rounds,threads):
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.linear_model import LogisticRegression
    from threadpoolctl import threadpool_limits
    from xgboost import XGBClassifier

    close,scale,z=v9._coordinates(x,names)
    target=np.log(price/close)/scale
    good=enc[np.isfinite(target[enc])]
    if len(good)<max(100,int(np.ceil(MIN_CONTINUOUS_COVERAGE*len(enc)))):
        raise ValueError("insufficient verified expiration targets for V10")
    params=dict(n_estimators=160,max_depth=4,learning_rate=.035,min_child_weight=20,
                reg_lambda=12.,subsample=.85,colsample_bytree=.85,tree_method="hist",
                n_jobs=threads,random_state=73115,eval_metric="logloss")
    # Official-only quantiles use the same architecture and scale as V9,
    # isolating the target change. Quantile spread is conditional on features.
    with threadpool_limits(limits=threads):
        models=[HistGradientBoostingRegressor(loss="quantile",quantile=float(level),
                    max_iter=rounds,learning_rate=.05,max_leaf_nodes=15,min_samples_leaf=30,
                    l2_regularization=4.,early_stopping=False,random_state=73115).fit(x[good],target[good])
                for level in v9.LEVELS]
        baseline=XGBClassifier(**params).fit(x[enc],y[enc])
        xx,yy,weight=build_threshold_training(x[enc],y[enc],target[enc],z[enc])
        joint=XGBClassifier(**params,monotone_constraints=tuple([0]*x.shape[1]+[-1]))
        joint.fit(xx,yy,sample_weight=weight)

        def raw(idx):
            return _raw(models,baseline,joint,x[idx],z[idx])[0]
        pc,pg=raw(cal),raw(gate)
        calibrators={k:LogisticRegression(max_iter=500).fit(_logit(p).reshape(-1,1),y[cal])
                     for k,p in pc.items()}
        # A decreasing calibration slope would break the threshold-monotone
        # model; use identity instead. Gate selection uses the same mapping.
        calibrators={k:(lr if lr.coef_[0,0]>=0 else None) for k,lr in calibrators.items()}
        thresholds={k:choose_gate(y[gate],_calibrate(calibrators[k],p))["threshold"]
                    for k,p in pg.items()}
    return (models,baseline,joint,calibrators,
            dict(binary_fit=len(enc),continuous_fit=len(good),auxiliary_rows=len(xx)-len(enc)),
            thresholds)


def _raw(models,baseline,joint,x,z):
    quant=np.column_stack([m.predict(x) for m in models])
    values=v9.distribution_probabilities(quant,z)
    p=baseline.predict_proba(x)[:,1].astype(float)
    q=_joint_probability(joint,x,z)
    values.update(binary_xgb=p,joint_cdf=q,
                  joint_binary_blend=.5*(p+q))
    return values,quant


def _calibrate(model,p):
    return np.asarray(p,dtype=float) if model is None else model.predict_proba(_logit(p).reshape(-1,1))[:,1]


def _score(stage,x,names,threads):
    from threadpoolctl import threadpool_limits
    _,_,z=v9._coordinates(x,names)
    models,baseline,joint,calibrators,_,_=stage
    with threadpool_limits(limits=threads):
        raw,quant=_raw(models,baseline,joint,x,z)
        values={k:_calibrate(calibrators[k],p) for k,p in raw.items()}
    return values,quant


def run_experiment(x,y,price,names,*,rounds=120,threads=4):
    x,y,price=np.asarray(x,dtype=float),np.asarray(y),np.asarray(price,dtype=float)
    if (y.shape!=(len(x),) or price.shape!=y.shape or not np.isin(y,[0,1]).all()
        or np.isinf(price).any() or np.any(price[np.isfinite(price)]<=0)
        or min(rounds,threads)<1):
        raise ValueError("invalid targets or settings")
    v9._coordinates(x,names)
    pooled={}
    labels=[]
    indices=[]
    quants=[]
    reports=[]
    for enc,tune,cal,val in research_folds(len(y)):
        calibration,gate=split_calibration(cal)
        stage=_fit(x,y,price,names,enc,calibration,gate,rounds=rounds,threads=threads)
        values,quant=_score(stage,x[val],names,threads)
        for k,p in values.items():
            pooled.setdefault(k,[]).extend(p)
        labels.extend(y[val])
        indices.extend(val)
        quants.extend(quant)
        # Hold actual market features fixed; vary only the hypothetical CDF
        # threshold. This does not claim monotonicity across different markets.
        probes=np.column_stack([_joint_probability(stage[2],x[val],np.full(len(val),z))
                                for z in THRESHOLDS])
        violations=int(np.sum(np.any(np.diff(probes,axis=1)>1e-7,axis=1)))
        reports.append(dict(**stage[4],unused_tuning=len(tune),calibration=len(calibration),
                            gate=len(gate),validation=len(val),thresholds=stage[-1],
                            monotonicity_violations=violations,
                            metrics={k:_metrics(y[val],p) for k,p in values.items()},
                            gate_metrics={k:gate_metrics(y[val],p,stage[-1][k]) for k,p in values.items()}))
    idx=np.asarray(indices)
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,
                evaluated_markets=len(idx),folds=reports,
                distribution_diagnostics=v9._diagnostics(x[idx],price[idx],names,np.asarray(quants)),
                **_summaries(np.asarray(labels),{k:np.asarray(v) for k,v in pooled.items()},"binary_xgb"))


def run(root,rounds=120,threads=4):
    return v9.run(root,rounds,threads,official_only=True,experiment=run_experiment,fit=_fit,score=_score)


def main():
    from .config import BootstrapSettings
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--rounds",type=int,default=120)
    parser.add_argument("--threads",type=int,default=4)
    args=parser.parse_args()
    print(json.dumps(run(args.root,args.rounds,args.threads),indent=2,allow_nan=False))


if __name__=="__main__":
    main()
