"""Offline V3 research. No model promotion, live integration, or order execution."""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import median

from .joint_momentum import NS, finite, mid, reference, assess_joint_momentum
from .joint_momentum_v2 import fresh, contiguous, pressure, assess_joint_momentum_v2
from .momentum_replay import read_rows, forward_label


def features(rows, i, sign):
    """Features from the current and past records ONLY; side is fixed at decision time."""
    row=rows[i]
    t=row["prediction_ts_ns"]
    history=contiguous(rows[max(0,i-128):i+1],row["market_ticker"],t)
    if not history or history[-1] is not row or len(history)<8:
        return None
    def anchor(h):
        return next((r for r in reversed(history[:-1]) if h*NS<=t-r["prediction_ts_ns"]<=(h+3)*NS),None)
    anchors={h:anchor(h) for h in (3,5,10,15,30)}
    if anchors[15] is None or anchors[5] is None:
        return None
    def numeric(r,key):
        v=r.get(key) if r is not None else None
        return float(v) if finite(v) else None
    def diff(a,b,factor=1):
        return factor*(a-b) if a is not None and b is not None else None
    def bid(r):
        return r["kalshi_yes_bid"] if sign==1 else 1-r["kalshi_yes_ask"]
    def ask(r):
        return r["kalshi_yes_ask"] if sign==1 else 1-r["kalshi_yes_bid"]
    p=numeric(row,"p_yes")
    ref=reference(row)
    strike=numeric(row,"strike")
    f={"side":sign,"mid":.5+sign*(mid(row)-.5),"spread":ask(row)-bid(row),
       "remaining":numeric(row,"seconds_remaining"),
       "model":.5+sign*(p-.5) if p is not None else None,
       "component_disagreement":numeric(row,"component_disagreement"),
       "strike_gap":diff(ref,strike,sign*10000/strike) if strike and strike>0 else None,
       "quote_age":numeric(row["feed_quality"],"kalshi_stale_seconds"),
       "volume":numeric(row,"kalshi_taker_total_volume_10s")}
    for name in ("flow","depth"):
        f[name]=pressure(row,sign,name)
        values=[pressure(r,sign,name) for r in history[-3:]]
        f[name+"_recent"]=median(values) if len(values)==3 and all(v is not None for v in values) else None
    for h,a in anchors.items():
        f[f"mid_{h}"]=diff(mid(row),mid(a) if a else None,sign)
        f[f"bid_{h}"]=diff(bid(row),bid(a) if a else None)
        f[f"spread_{h}"]=diff(ask(row)-bid(row),ask(a)-bid(a) if a else None)
        f[f"model_{h}"]=diff(p,numeric(a,"p_yes"),sign)
        f[f"brti_{h}"]=diff(ref,reference(a) if a else None,sign*10000/strike) if strike and strike>0 else None
        for name in ("flow","depth"):
            f[f"{name}_{h}"]=diff(f[name],pressure(a,sign,name) if a else None)
    for h in (5,15,30):
        path=[sign*mid(r) for r in history if t-r["prediction_ts_ns"]<=h*NS]
        steps=[b-a for a,b in zip(path,path[1:])]
        travel=sum(abs(x) for x in steps)
        f[f"efficiency_{h}"]=(path[-1]-path[0])/travel if travel>1e-12 else 0.
        f[f"pullback_{h}"]=max(path)-path[-1]
        f[f"travel_{h}"]=travel
    return f


def market_folds(markets):
    """Ordered expanding train / calibration / test; purge overlapping market intervals."""
    ordered=sorted(markets,key=lambda x:(x[1],x[0]))
    n=len(ordered)
    if n<60:
        raise ValueError("At least 60 labeled markets required")
    boundaries=[n//2,n*2//3,n*5//6,n]
    folds=[]
    for lo,hi in zip(boundaries,boundaries[1:]):
        cal_start=lo-max(10,n//10)
        cal_raw=ordered[cal_start:lo]
        test=ordered[lo:hi]
        cal=[m for m in cal_raw if m[2]<test[0][1]]
        train=[m for m in ordered[:cal_start] if cal and m[2]<cal[0][1]]
        if min(len(train),len(cal),len(test))<5:
            raise ValueError("Insufficient disjoint chronological markets")
        folds.append(tuple([m[0] for m in group] for group in (train,cal,test)))
    return folds


def score_policy(continuation,adverse,confirmed,high):
    n=len(continuation)
    nc=sum(bool(x) for x in confirmed)
    nh=sum(bool(x) for x in high)
    c=sum(int(y) for y,selected in zip(continuation,confirmed) if selected)
    a=sum(int(y) for y,selected in zip(adverse,confirmed) if selected)
    h=sum(int(y) for y,selected in zip(adverse,high) if selected)
    def ratio(a,b):
        return float(a/b) if b else None
    return {"rows":n,"base_continuation_rate":ratio(sum(continuation),n),
            "base_adverse_rate":ratio(sum(adverse),n),"confirmed":nc,
            "confirmation_coverage":ratio(nc,n),"continuation_precision":ratio(c,nc),
            "adverse_rate_when_confirmed":ratio(a,nc),"high_risk":nh,
            "high_risk_coverage":ratio(nh,n),"high_risk_adverse_rate":ratio(h,nh),
            "high_risk_recall":ratio(h,sum(adverse))}


def dataset(root,days):
    paths=sorted(Path(root).glob("predictions/*/predictions.jsonl"))[-days:]
    markets=defaultdict(list)
    for path in paths:
        for r in read_rows(path):
            if r["market_ticker"].startswith("KXBTC15M-"):
                markets[r["market_ticker"]].append(r)
    examples=[]
    bounds=[]
    for ticker,rows in markets.items():
        rows.sort(key=lambda r:r["prediction_ts_ns"])
        # Do not silently deduplicate ambiguous repeated timestamps.
        if any(a["prediction_ts_ns"]==b["prediction_ts_ns"] for a,b in zip(rows,rows[1:])):
            continue
        last=None
        before=len(examples)
        for i,row in enumerate(rows):
            t=row["prediction_ts_ns"]
            if last is not None and t-last<20*NS:
                continue
            if not fresh(row,ticker) or mid(row)==.5:
                continue
            sign=1 if mid(row)>.5 else -1
            ask=row["kalshi_yes_ask"] if sign==1 else 1-row["kalshi_yes_bid"]
            if ask<.51-1e-9:
                continue
            f=features(rows,i,sign)
            if f is None:
                continue
            # Labels are strictly after the feature cutoff, within the same stream.
            label=forward_label(rows,i,sign)
            if label is None:
                continue
            history=rows[max(0,i-128):i+1]
            v1=assess_joint_momentum(history,now_ns=t,market_ticker=ticker)
            v2=assess_joint_momentum_v2(history,now_ns=t,market_ticker=ticker)
            examples.append((ticker,t,f,label,v1,v2))
            last=t
        if len(examples)>before:
            bounds.append((ticker,rows[0]["prediction_ts_ns"],rows[-1]["prediction_ts_ns"]))
    return examples,bounds,len(paths)


def run(root,days=7):
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import brier_score_loss, log_loss
    from threadpoolctl import threadpool_limits

    examples,bounds,files=dataset(root,days)
    folds=market_folds(bounds)
    keys=sorted(examples[0][2])
    X=np.asarray([[e[2][k] if e[2][k] is not None else np.nan for k in keys] for e in examples],dtype=float)
    Y=np.asarray([e[3] for e in examples],dtype=int)
    market=np.asarray([e[0] for e in examples])
    policies=("V1","V2","V3_3pct","V3_10pct")
    pooled={p:[] for p in policies}
    reports=[]
    all_pred=[]
    all_y=[]
    all_climatology=[]
    def indices(ids):
        return np.flatnonzero(np.isin(market,ids))
    with threadpool_limits(limits=4):
        for train_ids,cal_ids,test_ids in folds:
            tr,ca,te=map(indices,(train_ids,cal_ids,test_ids))
            if any(len(np.unique(Y[idx,j]))!=2 for idx in (tr,ca) for j in (0,1)):
                raise ValueError("Both event classes required in train and calibration")
            predictions=[]
            for j in (0,1):
                model=HistGradientBoostingClassifier(max_iter=120,max_leaf_nodes=15,min_samples_leaf=40,
                    learning_rate=.06,l2_regularization=2,early_stopping=False,random_state=42)
                model.fit(X[tr],Y[tr,j])
                def logits(idx):
                    prob=np.clip(model.predict_proba(X[idx])[:,1],1e-6,1-1e-6)
                    return np.log(prob/(1-prob)).reshape(-1,1)
                calibrator=LogisticRegression(C=1.0,random_state=42).fit(logits(ca),Y[ca,j])
                predictions.append((calibrator.predict_proba(logits(ca))[:,1],
                                    calibrator.predict_proba(logits(te))[:,1]))
            cc,ct=predictions[0]
            ac,at=predictions[1]
            cal_score=cc-ac
            test_score=ct-at
            # Validation thresholds are frozen before the test fold; abstain on ties.
            risk_threshold=float(np.quantile(ac,.55))
            high=at>risk_threshold
            fold_metrics={}
            for policy in policies:
                if policy in ("V1","V2"):
                    col=4 if policy=="V1" else 5
                    confirmed=np.asarray([examples[i][col]["momentum"]=="CONFIRMED" for i in te])
                    warning=np.asarray([examples[i][col]["risk"]=="HIGH" for i in te])
                else:
                    coverage=.03 if policy=="V3_3pct" else .10
                    threshold=float(np.quantile(cal_score,1-coverage))
                    confirmed=(test_score>threshold)&~high
                    warning=high
                fold_metrics[policy]=score_policy(Y[te,0],Y[te,1],confirmed,warning)
                pooled[policy].extend(zip(Y[te,0],Y[te,1],confirmed,warning))
            reports.append({"train_markets":len(train_ids),"calibration_markets":len(cal_ids),
                            "test_markets":len(test_ids),"test_rows":len(te),"metrics":fold_metrics})
            all_y.extend(Y[te].tolist())
            all_pred.extend(np.column_stack((ct,at)).tolist())
            all_climatology.extend(np.tile(Y[tr].mean(axis=0),(len(te),1)).tolist())
    y=np.asarray(all_y)
    pred=np.asarray(all_pred)
    climate=np.asarray(all_climatology)
    proper={}
    for j,name in enumerate(("continuation","adverse_excursion")):
        proper[name]={"brier":float(brier_score_loss(y[:,j],pred[:,j])),
                      "base_rate_brier":float(brier_score_loss(y[:,j],climate[:,j])),
                      "log_loss":float(log_loss(y[:,j],pred[:,j],labels=[0,1])),
                      "base_rate_log_loss":float(log_loss(y[:,j],climate[:,j],labels=[0,1]))}
    return {"status":"RESEARCH_ONLY","files":files,"labeled_markets":len(bounds),
            "labeled_rows":len(examples),"features":len(keys),"sample_spacing_seconds":20,
            "horizon_seconds":15,"results":{k:score_policy(*zip(*v)) for k,v in pooled.items()},
            "probability_metrics":proper,"folds":reports,
            "limitations":"Exploratory historical folds, not an untouched prospective lockbox. Observations within markets remain dependent. Midpoint outcomes are not executable returns. No promotion or trading decision."}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path("data/bootstrap"))
    parser.add_argument("--days",type=int,default=7)
    args=parser.parse_args()
    if not 1<=args.days<=365:
        parser.error("--days must be 1..365")
    print(json.dumps(run(args.root,args.days),indent=2,allow_nan=False))


if __name__=="__main__":
    main()
