"""Fast, isolated noncommercial research on pinned Kalshi Eye top-ten snapshots.

Source: https://huggingface.co/datasets/KalshiEye/kalshi-order-book-sample
CC BY-NC 4.0. No live artifacts, order execution or promotion.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

NS=10**9
DATE="2026-10-25"
DAY_START=int(datetime(2026,10,25,tzinfo=timezone.utc).timestamp())*NS
INCIDENT_START=DAY_START+10*3600*NS
INCIDENT_END=INCIDENT_START+3600*NS
REVISION="1547cd11c706cf932af1620d53b584a8d9cb19eb"
BASE=f"https://huggingface.co/datasets/KalshiEye/kalshi-order-book-sample/resolve/{REVISION}/"
FILES={
 "snapshots":("kalshieye-data/book_snap_1s/date=2026-10-25/series=KXBTC15M/book_snap_1s-KXBTC15M-2026-10-25.parquet","23a7d862d42c9d56a218c093480d54115b3864edd797cf769d320a171669a9a2"),
 "markets":("kalshieye-data/markets/date=2026-10-25/markets-2026-10-25.parquet","1f2dd387a4044c79e0326b10d4ea757bf37e652d5ee12821e984961a73420eb8"),
}
COLS=[f"{side}_{field}_{i}" for side in ("bid","ask") for field in ("px","sz") for i in range(10)]


def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()


def download(root, files=None):
    import httpx
    folder=Path(root)/"research"/"noncommercial"/"kalshieye"/REVISION
    folder.mkdir(parents=True,exist_ok=True)
    result={}
    with httpx.Client(follow_redirects=True,timeout=httpx.Timeout(60.,connect=30.)) as client:
        for name,(relative,expected) in (FILES if files is None else files).items():
            path=folder/Path(relative).name
            if not path.exists() or digest(path)!=expected:
                partial=path.with_suffix(".partial")
                h=hashlib.sha256()
                size=0
                try:
                    with client.stream("GET",BASE+relative) as response:
                        response.raise_for_status()
                        with partial.open("wb") as f:
                            for chunk in response.iter_bytes(chunk_size=1024*1024):
                                size+=len(chunk)
                                if size>1024**3:
                                    raise ValueError("Archive exceeds 1 GiB per-file safety limit")
                                f.write(chunk);h.update(chunk)
                    if h.hexdigest()!=expected:
                        raise ValueError(f"Checksum mismatch: {name}")
                    partial.replace(path)
                finally:
                    partial.unlink(missing_ok=True)
            result[name]=path
    return result


def finite(v):
    return type(v) in (float,int) and math.isfinite(v)


def snapshot(row):
    """Already in YES coordinates. Do not complement NO asks a second time."""
    sides=[]
    for side in ("bid","ask"):
        ladder=[]
        empty=False
        for i in range(10):
            p,q=row[f"{side}_px_{i}"],row[f"{side}_sz_{i}"]
            if p is None and q is None:
                empty=True
                continue
            if empty or not finite(p) or not finite(q) or not 0<=p<=1 or q<=0:
                return None
            if ladder and not (p<ladder[-1][0] if side=="bid" else p>ladder[-1][0]):
                return None
            ladder.append((float(p),float(q)))
        if not ladder:
            return None
        sides.append(ladder)
    b,a=sides
    if not 0<b[0][0]<=a[0][0]<1:
        return None
    return b,a


def mid(book):
    return (book[0][0][0]+book[1][0][0])/2


def orient(book,sign):
    if sign==1:
        return book
    return ([(1-p,q) for p,q in book[1]],[(1-p,q) for p,q in book[0]])


def imbalance(a,b):
    return (a-b)/(a+b) if a+b>0 else 0.


def extract(history,sign,remaining):
    books=[orient(b,sign) for b in history]
    b,a=books[-1]
    bp,bq=b[0];ap,aq=a[0]
    m=(bp+ap)/2
    base={"side":sign,"mid":m,"spread":ap-bp,"remaining":remaining,
          "bid_size":bq,"ask_size":aq,"imbalance":imbalance(bq,aq),
          "microprice_edge":(ap*bq+bp*aq)/(bq+aq)-m}
    depth={}
    for n in (3,5,10):
        x,y=sum(q for _,q in b[:n]),sum(q for _,q in a[:n])
        depth.update({f"bid_top{n}":x,f"ask_top{n}":y,f"imbalance_top{n}":imbalance(x,y)})
    for w in (2,5,10,15,30):
        ob,oa=books[-1-w]
        old=(ob[0][0]+oa[0][0])/2
        path=[mid(x) for x in books[-w-1:]]
        travel=sum(abs(y-x) for x,y in zip(path,path[1:]))
        base.update({f"mid_{w}":m-old,f"bid_{w}":bp-ob[0][0],
                     f"spread_{w}":ap-bp-(oa[0][0]-ob[0][0]),
                     f"travel_{w}":travel,f"pullback_{w}":max(path)-m,
                     f"efficiency_{w}":(m-old)/travel if travel>1e-12 else 0.,
                     f"best_imbalance_change_{w}":imbalance(bq,aq)-imbalance(ob[0][1],oa[0][1])})
        # Snapshot net changes, NOT individual orders, fills, or cancellation counts.
        for name,current,prior in (("bid",b,ob),("ask",a,oa)):
            for n in (3,10):
                depth[f"{name}_net_top{n}_{w}"]=sum(q for _,q in current[:n])-sum(q for _,q in prior[:n])
        depth[f"imbalance_change_{w}"]=depth["imbalance_top10"]-imbalance(sum(q for _,q in ob),sum(q for _,q in oa))
    base["mid_acceleration"]=base["mid_5"]/5-(base["mid_15"]-base["mid_5"])/10
    return base,depth


def examples_for_market(rows,opened,closed,horizon=15):
    if horizon not in (5,10,15,30,60):
        raise ValueError('Unsupported horizon')
    rows=sorted(rows,key=lambda r:r[0])
    if any(a[0]==b[0] for a,b in zip(rows,rows[1:])):
        return []
    output=[]
    last=None
    for i in range(30,len(rows)-horizon):
        t,book=rows[i]
        if last is not None and t-last<(horizon+5)*NS:
            continue
        start,end=t-30*NS,t+horizon*NS
        if start<max(opened,DAY_START) or end>=min(closed,DAY_START+86400*NS):
            continue
        if start<INCIDENT_END and end>=INCIDENT_START:
            continue
        window=rows[i-30:i+horizon+1]
        if any(ts!=start+j*NS or b is None for j,(ts,b) in enumerate(window)):
            continue
        m=mid(book)
        if abs(m-.5)<1e-9:
            continue
        sign=1 if m>.5 else -1
        if orient(book,sign)[1][0][0]<.51-1e-9:
            continue
        base,depth=extract([b for _,b in window[:31]],sign,(closed-t)/NS)
        moves=[sign*(mid(b)-m) for _,b in window[31:]]
        label=(moves[-1]>=.01-1e-9,min(moves)<=-.02+1e-9)
        output.append((t,base,depth,label))
        last=t
    return output


def load(paths,horizon=15):
    import pyarrow as pa
    import pyarrow.parquet as pq
    m=pq.ParquetFile(paths["markets"]).read(columns=["ticker","series","open_ts","close_ts"])
    md=m.to_pydict()
    opened=m["open_ts"].cast(pa.int64()).to_pylist()
    closed=m["close_ts"].cast(pa.int64()).to_pylist()
    # Require nanosecond Arrow timestamps rather than guessing units.
    for field in ("open_ts","close_ts"):
        if not pa.types.is_timestamp(m[field].type) or m[field].type.unit!="ns":
            raise ValueError("Unexpected market timestamp schema")
    bounds={}
    for ticker,series,o,c in zip(md["ticker"],md["series"],opened,closed):
        if series=="KXBTC15M" and type(o) is int and type(c) is int and o<c:
            if ticker in bounds and bounds[ticker]!=(o,c):
                raise ValueError("Conflicting market metadata")
            bounds[ticker]=(o,c)
    table=pq.ParquetFile(paths["snapshots"]).read(columns=["ts","ticker","series"]+COLS)
    if not pa.types.is_timestamp(table["ts"].type) or table["ts"].type.unit!="ns":
        raise ValueError("Unexpected snapshot timestamp schema")
    rows=defaultdict(list)
    ts=table["ts"].cast(pa.int64()).to_pylist()
    data=table.drop(["ts"]).to_pylist()
    for t,r in zip(ts,data):
        if r["series"]=="KXBTC15M" and r["ticker"] in bounds and type(t) is int:
            rows[r["ticker"]].append((t,snapshot(r)))
    examples=[]
    valid=[]
    for ticker,group in rows.items():
        o,c=bounds[ticker]
        ex=examples_for_market(group,o,c,horizon=horizon)
        if ex:
            valid.append((ticker,o,c))
            examples.extend((ticker,*x) for x in ex)
    return examples,valid,{"snapshot_rows":len(data),"metadata_markets":len(bounds),
                           "snapshot_markets":len(rows),"labeled_markets":len(valid),
                           "labeled_rows":len(examples)}


# Self-contained archive metrics; deliberately independent of live research modules.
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


def match_threshold(scores, allowed, count):
    import numpy as np
    selected=np.sort(np.asarray(scores)[allowed])[::-1]
    if count<=0 or not len(selected):
        return 1.0
    if count>=len(selected):
        return float(np.nextafter(selected[-1],-np.inf))
    # Strict comparison abstains when the cutoff is tied.
    return float(selected[count])


def policy_metrics(y, confirmed, high):
    import numpy as np
    result=score_policy(y[:,0],y[:,1],confirmed,high)
    clean=(y[:,0]==1)&(y[:,1]==0)
    n=int(np.count_nonzero(confirmed))
    result["base_clean_rate"]=float(clean.mean())
    result["clean_precision"]=float(clean[confirmed].mean()) if n else None
    result["clean_confirmed"]=int(np.count_nonzero(clean&confirmed))
    return result


def benchmark(examples,bounds,event_features=None):
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import brier_score_loss,log_loss
    from threadpoolctl import threadpool_limits
    if len(bounds)<60 or len(examples)<300:
        return {"status":"INSUFFICIENT_ARCHIVE_EVIDENCE"}
    def matrix(fs):
        keys=sorted(fs[0])
        return np.asarray([[f[k] for k in keys] for f in fs],dtype=float)
    X={"TOP1":matrix([e[2] for e in examples]),
       "TOP10":matrix([{**e[2],**e[3]} for e in examples])}
    if event_features is not None:
        if len(event_features)!=len(examples):
            raise ValueError("Event feature alignment mismatch")
        X["TICK"]=matrix([{**e[2],**e[3],**f} for e,f in zip(examples,event_features)])
    y=np.asarray([e[4] for e in examples],dtype=int)
    ticker=np.asarray([e[0] for e in examples])
    labels=(y[:,0],y[:,1],((y[:,0]==1)&(y[:,1]==0)).astype(int))
    pooled=defaultdict(list)
    probs=defaultdict(list)
    reports=[]
    try:
        folds=market_folds(bounds)
    except ValueError as exc:
        return {"status":"INSUFFICIENT_DISJOINT_MARKETS","reason":str(exc)}
    with threadpool_limits(limits=4):
        for fold in folds:
            tr,ca,te=[np.flatnonzero(np.isin(ticker,ids)) for ids in fold]
            if any(len(np.unique(label[ix]))<2 for label in labels for ix in (tr,ca)):
                return {"status":"INSUFFICIENT_CLASS_EVIDENCE"}
            forecasts={}
            for name,x in X.items():
                for j,label in enumerate(labels):
                    model=HistGradientBoostingClassifier(max_iter=120,max_leaf_nodes=15,min_samples_leaf=25,
                        learning_rate=.06,l2_regularization=2,early_stopping=False,random_state=42).fit(x[tr],label[tr])
                    def logits(ix):
                        p=np.clip(model.predict_proba(x[ix])[:,1],1e-6,1-1e-6)
                        return np.log(p/(1-p)).reshape(-1,1)
                    cal=LogisticRegression(C=1.,random_state=42).fit(logits(ca),label[ca])
                    pc,pt=[cal.predict_proba(logits(ix))[:,1] for ix in (ca,te)]
                    forecasts[name,j]=(pc,pt)
                    probs[name,j].extend(zip(label[te].tolist(),pt.tolist(),[float(label[tr].mean())]*len(te)))
            metrics={}
            base_risk_cal,base_risk_test=forecasts["TOP1",1]
            risk_cut=float(np.quantile(base_risk_cal,.55))
            count=int((base_risk_cal>risk_cut).sum())
            for name in X:
                ac,at=forecasts[name,1]
                cc,ct=forecasts[name,2]
                threshold=risk_cut if name=="TOP1" else match_threshold(ac,np.ones(len(ca),dtype=bool),count)
                hc,ht=ac>threshold,at>threshold
                for suffix,coverage in (("3pct",.03),("10pct",.10)):
                    cut=match_threshold(cc,~hc,int(len(ca)*coverage))
                    confirm=(ct>cut)&~ht
                    key=name+"_"+suffix
                    metrics[key]=policy_metrics(y[te],confirm,ht)
                    pooled[key].extend(zip(y[te].tolist(),confirm.tolist(),ht.tolist()))
            reports.append({"train_markets":len(fold[0]),"calibration_markets":len(fold[1]),
                            "test_markets":len(fold[2]),"metrics":metrics})
    proper={}
    for (name,j),values in probs.items():
        a,p,b=zip(*values)
        proper[name+"_"+("continuation","adverse","clean")[j]]={"brier":float(brier_score_loss(a,p)),
            "base_rate_brier":float(brier_score_loss(a,b)),"log_loss":float(log_loss(a,p,labels=[0,1]))}
    result={}
    for name,values in pooled.items():
        a,c,h=zip(*values)
        result[name]=policy_metrics(np.asarray(a),np.asarray(c,dtype=bool),np.asarray(h,dtype=bool))
    return {"status":"RESEARCH_ONLY","results":result,"probability_metrics":proper,"folds":reports,
            "features":{name:x.shape[1] for name,x in X.items()}}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path("data/bootstrap"))
    p.add_argument("--noncommercial-research",action="store_true",
                   help="Confirm use only for noncommercial research under CC BY-NC 4.0")
    p.add_argument("--audit-only",action="store_true")
    args=p.parse_args()
    if not args.noncommercial_research:
        p.error("Noncommercial research only; explicit --noncommercial-research required. Do not use for live trading.")
    paths=download(args.root)
    examples,bounds,audit=load(paths)
    report={"source":"Kalshi Eye / kalshi-order-book-sample","revision":REVISION,"date":DATE,
            "license":"CC BY-NC 4.0","checksum_verified":True,"audit":audit,
            "status":"AUDIT_ONLY","horizon_seconds":15,"sample_spacing_seconds":20,
            "limitations":"Top ten snapshots only. No raw delta or trade flow, no local model/BRTI reconstruction. Excludes 10:00-11:00 UTC incident hour; requires every observed second, rejects gaps. Midpoint labels not executable returns. Historical-only noncommercial research, no model export or promotion."}
    if not args.audit_only:
        report.update(benchmark(examples,bounds))
    print(json.dumps(report,indent=2,allow_nan=False))


if __name__=="__main__":
    main()
