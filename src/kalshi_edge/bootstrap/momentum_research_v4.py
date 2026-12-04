"""V4 joint continuation / adverse-excursion research on V3's identical cohort.

Four joint classes: neither, adverse only, continuation only (clean), both.
Research only. Does not write live models or send orders.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .momentum_research_v3 import dataset, market_folds, score_policy


def joint_labels(y):
    return 2*np.asarray(y[:,0],dtype=int)+np.asarray(y[:,1],dtype=int)


def marginals(p):
    return p[:,2], p[:,2]+p[:,3], p[:,1]+p[:,3]


def temperature_scale(p, temperature):
    z=np.log(np.clip(p,1e-12,1))/temperature
    z-=z.max(axis=1,keepdims=True)
    e=np.exp(z)
    return e/e.sum(axis=1,keepdims=True)


def match_threshold(scores, allowed, count):
    selected=np.sort(np.asarray(scores)[allowed])[::-1]
    if count<=0 or not len(selected):
        return 1.0
    if count>=len(selected):
        return float(np.nextafter(selected[-1],-np.inf))
    # Strict comparison abstains when the cutoff is tied.
    return float(selected[count])


def policy_metrics(y, confirmed, high):
    result=score_policy(y[:,0],y[:,1],confirmed,high)
    clean=(y[:,0]==1)&(y[:,1]==0)
    n=int(np.count_nonzero(confirmed))
    result["base_clean_rate"]=float(clean.mean())
    result["clean_precision"]=float(clean[confirmed].mean()) if n else None
    result["clean_confirmed"]=int(np.count_nonzero(clean&confirmed))
    return result


def augment(f):
    """Only algebraic transforms of features available at decision time."""
    f=dict(f)
    def combine(a,b,fn):
        x,y=f.get(a),f.get(b)
        return fn(x,y) if x is not None and y is not None else None
    f["mid_acceleration"]=combine("mid_5","mid_15",lambda a,b:a/5-(b-a)/10)
    f["brti_acceleration"]=combine("brti_5","brti_15",lambda a,b:a/5-(b-a)/10)
    f["price_headroom"]=1-f["mid"]
    f["depth_flow_agreement"]=combine("depth","flow",lambda a,b:a*b)
    f["spread_to_travel"]=combine("spread","travel_15",lambda a,b:a/max(b,.005))
    f["model_quote_gap"]=combine("model","mid",lambda a,b:a-b)
    f["strike_time_scale"]=combine("strike_gap","remaining",lambda a,b:a/max(b,1)**.5)
    return f


def run(root, days=7, device="cpu"):
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import brier_score_loss, log_loss
    from threadpoolctl import threadpool_limits
    from xgboost import XGBClassifier

    examples,bounds,files=dataset(root,days)
    folds=market_folds(bounds)
    keys=sorted(examples[0][2])
    augmented=[augment(e[2]) for e in examples]
    extended=sorted(augmented[0])
    def matrix(fs,names):
        return np.asarray([[f[k] if f[k] is not None else np.nan for k in names] for f in fs],dtype=np.float32)
    # V3 uses its original feature values and architecture on the same cohort.
    X=np.asarray([[e[2][k] if e[2][k] is not None else np.nan for k in keys] for e in examples],dtype=float)
    X4=matrix(augmented,extended)
    Y=np.asarray([e[3] for e in examples],dtype=int)
    J=joint_labels(Y)
    market=np.asarray([e[0] for e in examples])
    names=("V1","V2","V3_3pct","V3_10pct","V4_3pct","V4_10pct","V4_JOINT_RISK")
    pooled={name:[] for name in names}
    reports=[]
    prob={"V3_continuation":[],"V3_adverse":[],"V4_clean":[],"V4_continuation":[],"V4_adverse":[]}
    targets={name:[] for name in prob}
    climates={name:[] for name in prob}
    def indices(ids):
        return np.flatnonzero(np.isin(market,ids))
    with threadpool_limits(limits=4):
        for train_ids,cal_ids,test_ids in folds:
            tr,ca,te=map(indices,(train_ids,cal_ids,test_ids))
            if any(len(np.unique(Y[ix,j]))!=2 for ix in (tr,ca) for j in (0,1)) or len(np.unique(J[tr]))!=4:
                raise ValueError("Insufficient class diversity in chronological fit")
            predictions=[]
            for j in (0,1):
                model=HistGradientBoostingClassifier(max_iter=120,max_leaf_nodes=15,min_samples_leaf=40,
                    learning_rate=.06,l2_regularization=2,early_stopping=False,random_state=42)
                model.fit(X[tr],Y[tr,j])
                def logits(ix):
                    p=np.clip(model.predict_proba(X[ix])[:,1],1e-6,1-1e-6)
                    return np.log(p/(1-p)).reshape(-1,1)
                cal=LogisticRegression(C=1.0,random_state=42).fit(logits(ca),Y[ca,j])
                predictions.append((cal.predict_proba(logits(ca))[:,1],cal.predict_proba(logits(te))[:,1]))
            cc,ct=predictions[0]
            ac,at=predictions[1]

            joint=XGBClassifier(objective="multi:softprob",num_class=4,n_estimators=180,max_depth=4,
                learning_rate=.05,min_child_weight=12,subsample=.85,colsample_bytree=.85,
                reg_lambda=4,tree_method="hist",device=device,n_jobs=4,random_state=42)
            joint.fit(X4[tr],J[tr])
            actual=json.loads(joint.get_booster().save_config())["learner"]["generic_param"]["device"]
            if device=="cuda" and not actual.startswith("cuda"):
                raise RuntimeError("CUDA requested but XGBoost did not use CUDA; run --device cpu explicitly")
            raw_cal=joint.predict_proba(X4[ca])
            raw_test=joint.predict_proba(X4[te])
            # Temperature selection uses calibration only, never test labels.
            temp=min((.5,.75,1.,1.25,1.5,2.,3.),
                key=lambda t:log_loss(J[ca],temperature_scale(raw_cal,t),labels=[0,1,2,3]))
            clean_cal,cont_cal,adv_cal=marginals(temperature_scale(raw_cal,temp))
            clean_test,cont_test,adv_test=marginals(temperature_scale(raw_test,temp))
            risk_threshold=float(np.quantile(ac,.55))
            high_cal=ac>risk_threshold
            high=at>risk_threshold
            joint_threshold=match_threshold(adv_cal,np.ones(len(ca),dtype=bool),int(high_cal.sum()))
            joint_high=adv_test>joint_threshold
            masks={}
            for name,col in (("V1",4),("V2",5)):
                masks[name]=(np.asarray([examples[i][col]["momentum"]=="CONFIRMED" for i in te]),
                             np.asarray([examples[i][col]["risk"]=="HIGH" for i in te]))
            for suffix,coverage in (("3pct",.03),("10pct",.10)):
                threshold=float(np.quantile(cc-ac,1-coverage))
                v3_cal=(cc-ac>threshold)&~high_cal
                v4_threshold=match_threshold(clean_cal,~high_cal,int(v3_cal.sum()))
                masks["V3_"+suffix]=((ct-at>threshold)&~high,high)
                masks["V4_"+suffix]=((clean_test>v4_threshold)&~high,high)
            masks["V4_JOINT_RISK"]=(np.zeros(len(te),dtype=bool),joint_high)
            metrics={}
            for name,(confirm,warning) in masks.items():
                metrics[name]=policy_metrics(Y[te],confirm,warning)
                pooled[name].extend(zip(Y[te].tolist(),confirm.tolist(),warning.tolist()))
            for name,pred,target,base in (
                ("V3_continuation",ct,Y[te,0],Y[tr,0].mean()),
                ("V3_adverse",at,Y[te,1],Y[tr,1].mean()),
                ("V4_continuation",cont_test,Y[te,0],Y[tr,0].mean()),
                ("V4_adverse",adv_test,Y[te,1],Y[tr,1].mean()),
                ("V4_clean",clean_test,(J[te]==2).astype(int),(J[tr]==2).mean()),
            ):
                prob[name].extend(pred.tolist())
                targets[name].extend(target.tolist())
                climates[name].extend([float(base)]*len(te))
            reports.append({"train_markets":len(train_ids),"calibration_markets":len(cal_ids),
                            "test_markets":len(test_ids),"test_rows":len(te),"device":actual,
                            "temperature":temp,"metrics":metrics})
    proper={}
    for name in prob:
        y,p,b=targets[name],prob[name],climates[name]
        proper[name]={"brier":float(brier_score_loss(y,p)),"base_rate_brier":float(brier_score_loss(y,b)),
                      "log_loss":float(log_loss(y,p,labels=[0,1])),"base_rate_log_loss":float(log_loss(y,b,labels=[0,1]))}
    results={}
    for name,rows in pooled.items():
        y,c,h=zip(*rows)
        results[name]=policy_metrics(np.asarray(y),np.asarray(c,dtype=bool),np.asarray(h,dtype=bool))
    return {"status":"RESEARCH_ONLY","files":files,"labeled_markets":len(bounds),"labeled_rows":len(examples),
            "v3_features":len(keys),"v4_features":len(extended),"horizon_seconds":15,
            "sample_spacing_seconds":20,"requested_device":device,"results":results,
            "probability_metrics":proper,"folds":reports,
            "limitations":"Calibration-matched coverage, actual test coverage may differ. Reused exploratory markets; no independent prospective lockbox. Clean continuation uses sampled midpoint endpoint and adverse excursion, not fills or fees. V4 retains V3 risk gate for momentum; joint risk is a separate challenger. No live promotion."}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path("data/bootstrap"))
    parser.add_argument("--days",type=int,default=7)
    parser.add_argument("--device",choices=("cpu","cuda"),default="cpu")
    args=parser.parse_args()
    if not 1<=args.days<=365:
        parser.error("--days must be 1..365")
    print(json.dumps(run(args.root,args.days,args.device),indent=2,allow_nan=False))


if __name__=="__main__":
    main()
