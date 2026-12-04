"""Research-only V5: isolate added full-depth evidence on identical matched markets."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .momentum_depth import scan_captures
from .momentum_research_v3 import dataset, market_folds


def matched_cohort(examples,bounds,matched):
    indices=sorted(matched)
    selected=[examples[i] for i in indices]
    extended=[{**examples[i][2],**matched[i]} for i in indices]
    tickers={e[0] for e in selected}
    return selected,extended,[b for b in bounds if b[0] in tickers]


def readiness(markets,rows):
    if markets<60:
        return "INSUFFICIENT_CAPTURE_MARKETS"
    if rows<300:
        return "INSUFFICIENT_CAPTURE_ROWS"
    return "READY"


def run(root,days=7,audit_only=False):
    examples,bounds,files=dataset(root,days)
    matched,audit=scan_captures(root,examples)
    selected,extended,bounds=matched_cohort(examples,bounds,matched)
    status=readiness(len(bounds),len(selected))
    report={"status":status,"prediction_files":files,"available_prediction_rows":len(examples),
            "matched_markets":len(bounds),"matched_rows":len(selected),
            "minimum_markets":60,"minimum_rows":300,"capture_audit":audit,
            "match_coverage":len(selected)/len(examples) if examples else None,
            "horizon_seconds":15,"sample_spacing_seconds":20,
            "limitations":"Completed segments only. Book removals include both cancellations and fills; these cannot be separated from the capture. Historical midpoint labels are not executable prices or profits. No live promotion."}
    if status!="READY" or audit_only:
        return report

    import numpy as np
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import brier_score_loss, log_loss
    from threadpoolctl import threadpool_limits
    from .momentum_research_v4 import match_threshold, policy_metrics

    keys=sorted(selected[0][2])
    depth_keys=sorted(extended[0])
    def matrix(fs,names):
        return np.asarray([[f[k] if f[k] is not None else np.nan for k in names] for f in fs],dtype=float)
    X={"V3":matrix([e[2] for e in selected],keys),"V5":matrix(extended,depth_keys)}
    Y=np.asarray([e[3] for e in selected],dtype=int)
    clean=((Y[:,0]==1)&(Y[:,1]==0)).astype(int)
    labels={"continuation":Y[:,0],"adverse":Y[:,1],"clean":clean}
    market=np.asarray([e[0] for e in selected])
    try:
        folds=market_folds(bounds)
    except ValueError as exc:
        return {**report,"status":"INSUFFICIENT_DISJOINT_MARKETS","reason":str(exc)}
    def indices(ids):
        return np.flatnonzero(np.isin(market,ids))
    splits=[tuple(map(indices,fold)) for fold in folds]
    for tr,ca,te in splits:
        if len(tr)<50 or len(ca)<25 or len(te)<25 or any(
            len(np.unique(y[ix]))!=2 for y in labels.values() for ix in (tr,ca)):
            return {**report,"status":"INSUFFICIENT_FOLD_EVIDENCE",
                    "reason":"Need 50 training, 25 calibration, 25 test rows and both target classes in train/calibration."}

    policies=("V1","V2","V3_3pct","V3_10pct","V3_CLEAN_3pct","V3_CLEAN_10pct",
              "V5_3pct","V5_10pct","V5_CLEAN_3pct","V5_CLEAN_10pct")
    pooled={name:[] for name in policies}
    probability={f"{model}_{target}":[] for model in X for target in labels}
    fold_reports=[]
    with threadpool_limits(limits=4):
        for (train_ids,cal_ids,test_ids),(tr,ca,te) in zip(folds,splits):
            predictions={}
            for name,x in X.items():
                for target,y in labels.items():
                    model=HistGradientBoostingClassifier(max_iter=120,max_leaf_nodes=15,min_samples_leaf=40,
                        learning_rate=.06,l2_regularization=2,early_stopping=False,random_state=42)
                    model.fit(x[tr],y[tr])
                    def logits(ix):
                        p=np.clip(model.predict_proba(x[ix])[:,1],1e-6,1-1e-6)
                        return np.log(p/(1-p)).reshape(-1,1)
                    cal=LogisticRegression(C=1.0,random_state=42).fit(logits(ca),y[ca])
                    pc=cal.predict_proba(logits(ca))[:,1]
                    pt=cal.predict_proba(logits(te))[:,1]
                    predictions[name,target]=(pc,pt)
                    probability[f"{name}_{target}"].extend(zip(y[te].tolist(),pt.tolist(),
                                                              [float(y[tr].mean())]*len(te)))
            c3c,c3t=predictions["V3","continuation"]
            a3c,a3t=predictions["V3","adverse"]
            a5c,a5t=predictions["V5","adverse"]
            risk3=float(np.quantile(a3c,.55))
            high3c,high3t=a3c>risk3,a3t>risk3
            risk5=match_threshold(a5c,np.ones(len(ca),dtype=bool),int(high3c.sum()))
            high5c,high5t=a5c>risk5,a5t>risk5
            masks={}
            calibration_counts={}
            for name,col in (("V1",4),("V2",5)):
                masks[name]=(np.asarray([selected[i][col]["momentum"]=="CONFIRMED" for i in te]),
                             np.asarray([selected[i][col]["risk"]=="HIGH" for i in te]))
            for suffix,coverage in (("3pct",.03),("10pct",.10)):
                base_threshold=float(np.quantile(c3c-a3c,1-coverage))
                base_count=int(np.count_nonzero((c3c-a3c>base_threshold)&~high3c))
                masks["V3_"+suffix]=((c3t-a3t>base_threshold)&~high3t,high3t)
                calibration_counts["V3_"+suffix]=base_count
                for name,model,clean_head in (("V3_CLEAN","V3",True),("V5","V5",False),("V5_CLEAN","V5",True)):
                    hc,ht=(high3c,high3t) if model=="V3" else (high5c,high5t)
                    if clean_head:
                        sc,st=predictions[model,"clean"]
                    else:
                        c,t=predictions[model,"continuation"]
                        a,b=predictions[model,"adverse"]
                        sc,st=c-a,t-b
                    threshold=match_threshold(sc,~hc,base_count)
                    masks[name+"_"+suffix]=((st>threshold)&~ht,ht)
                    calibration_counts[name+"_"+suffix]=int(np.count_nonzero((sc>threshold)&~hc))
            metrics={}
            for name,(confirm,high) in masks.items():
                metrics[name]=policy_metrics(Y[te],confirm,high)
                pooled[name].extend(zip(Y[te].tolist(),confirm.tolist(),high.tolist()))
            fold_reports.append({"train_markets":len(train_ids),"calibration_markets":len(cal_ids),
                                 "test_markets":len(test_ids),"test_rows":len(te),
                                 "calibration_confirmation_counts":calibration_counts,"metrics":metrics})
    proper={}
    for name,values in probability.items():
        y,p,b=zip(*values)
        proper[name]={"brier":float(brier_score_loss(y,p)),
                      "base_rate_brier":float(brier_score_loss(y,b)),
                      "log_loss":float(log_loss(y,p,labels=[0,1])),
                      "base_rate_log_loss":float(log_loss(y,b,labels=[0,1]))}
    results={}
    for name,values in pooled.items():
        y,c,h=zip(*values)
        results[name]=policy_metrics(np.asarray(y),np.asarray(c,dtype=bool),np.asarray(h,dtype=bool))
    return {**report,"status":"RESEARCH_ONLY","v3_features":len(keys),
            "v5_features":len(depth_keys),"added_depth_features":len(depth_keys)-len(keys),
            "architecture":"HistGradientBoostingClassifier, same settings for both feature sets, 4 CPU threads",
            "results":results,"probability_metrics":proper,"folds":fold_reports,
            "comparison_note":"Identical matched rows and market folds; coverage matched on calibration only. Clean-target ablation on both feature sets. Actual test coverage can differ. No prospective lockbox."}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path("data/bootstrap"))
    p.add_argument("--days",type=int,default=7)
    p.add_argument("--audit-only",action="store_true")
    args=p.parse_args()
    if not 1<=args.days<=365:
        p.error("--days must be 1..365")
    print(json.dumps(run(args.root,args.days,args.audit_only),indent=2,allow_nan=False))


if __name__=="__main__":
    main()
