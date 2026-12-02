"""V12: causal Binance one-second candle microstructure research."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import json
from pathlib import Path
import sys

import numpy as np

from .platonic import _logit,_metrics,research_folds
from .xgb_v4 import split_calibration,choose_gate,gate_metrics
from .xgb_v5 import FILENAME,load_frozen
from .xgb_v5_historical import replay_frozen
from .xgb_v8 import _summaries
from .provenance import sha256_file

NS=1_000_000_000
WINDOWS=(5,15,30,60,120,300)
COLUMNS=("open","high","low","close","base_volume","trade_count","taker_buy_base")
PRICE=("rv_bps","abs_return_bps","net_return_bps","efficiency","range_bps",
       "jump_share","up_fraction","lag1","bipower_bps","range_vol_bps","reversal_fraction")
FLOW=("signed_flow","volume_log","trades_log","active_fraction","flow_price_alignment",
      "volume_concentration","trade_size_log","flow_acceleration")
QUALITY=("coverage","adjacent_fraction","last_age_s")
SEED=73115


def _validate_bars(t,a):
    if (t.ndim!=1 or a.shape!=(len(t),len(COLUMNS)) or not np.issubdtype(t.dtype,np.integer)
        or np.any(t<0) or np.any(t%NS) or np.any(np.diff(t)<=0) or not np.isfinite(a).all()):
        raise ValueError("invalid one-second archive timestamps or schema")
    if (np.any(a[:,:4]<=0) or np.any(a[:,1]<np.maximum(a[:,0],a[:,3]))
        or np.any(a[:,2]>np.minimum(a[:,0],a[:,3])) or np.any(a[:,4:]<0)
        or np.any(a[:,6]>a[:,4]+1e-8) or np.any(a[:,5]!=np.floor(a[:,5]))):
        raise ValueError("invalid one-second candle values")


def micro_features(t,a,cutoff):
    """Use completed candles only; never interpolate missing seconds."""
    t=np.asarray(t)
    a=np.asarray(a,dtype=float)
    _validate_bars(t,a)
    if not isinstance(cutoff,(int,np.integer)) or cutoff<0 or cutoff%NS:
        raise ValueError("invalid cutoff")
    end=int(np.searchsorted(t,cutoff-NS,side="right"))
    out={}
    for w in WINDOWS:
        start=int(np.searchsorted(t,cutoff-w*NS,side="left"))
        tt=t[start:end]
        v=a[start:end]
        n=len(tt)
        adjacent=np.diff(tt)==NS
        close=np.log(v[:,3]) if n else np.empty(0)
        r=np.diff(close)*10000
        r=r[adjacent]
        k=len(r)
        rv=float(np.sqrt(np.sum(r*r)))
        absr=float(np.abs(r).sum())
        # Net movement only across an uninterrupted path.
        net=float(r.sum()) if k==n-1 and k else 0.
        lag=0.
        if n>=3:
            contiguous=adjacent[:-1]&adjacent[1:]
            all_r=np.diff(close)*10000
            ra,rb=all_r[:-1][contiguous],all_r[1:][contiguous]
            if len(ra)>=3 and np.std(ra)>1e-9 and np.std(rb)>1e-9:
                lag=float(np.corrcoef(ra,rb)[0,1])
            bp=float(np.sqrt(np.pi/2*np.sum(np.abs(ra*rb))))
            reversal=float(np.mean(ra*rb<0)) if len(ra) else 0.
        else:
            bp=reversal=0.
        volume=v[:,4].sum()
        count=v[:,5].sum()
        signed=2*v[:,6]-v[:,4]
        flow=float(signed.sum()/volume) if volume>0 else 0.
        # Last half vs first half, defined by elapsed time rather than row count.
        recent=tt>=cutoff-w*NS//2
        def imbalance(mask):
            q=v[mask,4].sum()
            return float(signed[mask].sum()/q) if q>0 else 0.
        accel=imbalance(recent)-imbalance(~recent) if np.any(recent) and np.any(~recent) else 0.
        path_range=float(np.log(v[:,1].max()/v[:,2].min())*10000) if n else 0.
        range_vol=float(np.sqrt(np.sum(np.log(v[:,1]/v[:,2])**2)/(4*np.log(2)))*10000) if n else 0.
        jump=float(np.max(r*r)/(rv*rv)) if rv>0 else 0.
        values=dict(rv_bps=rv,abs_return_bps=absr,net_return_bps=net,
                    efficiency=abs(net)/absr if absr>0 else 0.,
                    range_bps=path_range,jump_share=jump,up_fraction=float(np.mean(r>0)) if k else 0.,
                    lag1=lag,bipower_bps=bp,range_vol_bps=range_vol,reversal_fraction=reversal,
                    signed_flow=flow,volume_log=float(np.log1p(volume)),trades_log=float(np.log1p(count)),
                    active_fraction=float(np.sum(v[:,5]>0)/w),
                    flow_price_alignment=float(np.sum(signed*np.sign(v[:,3]-v[:,0]))/volume) if volume>0 else 0.,
                    volume_concentration=float(np.sum((v[:,4]/volume)**2)) if volume>0 else 0.,
                    trade_size_log=float(np.log1p(volume/count)) if count>0 else 0.,
                    flow_acceleration=accel,coverage=n/w,adjacent_fraction=k/max(1,w-1),
                    last_age_s=(cutoff-int(tt[-1])-NS)/NS if n else float(w))
        out.update({f"w{w}_{key}":float(value) for key,value in values.items()})
    if not np.isfinite(list(out.values())).all():
        raise ValueError("nonfinite microstructure feature")
    return out


def load_micro(root,rows,hashes,*,symbol="BTCUSDT"):
    """Stream normalized days in chronological order, with exact provenance hashes."""
    import pyarrow.parquet as pq
    root=Path(root).resolve()
    used={}
    @lru_cache(maxsize=2)
    def day(d):
        relative=f"normalized/binance/1s/{symbol}-1s-{d.isoformat()}.parquet"
        path=root/relative
        expected=hashes.get(relative)
        if not expected or sha256_file(path)!=expected:
            raise ValueError(f"Binance day does not match dataset provenance: {relative}")
        table=pq.read_table(path,columns=["ts_ns",*COLUMNS])
        if any(column.null_count for column in table.columns):
            raise ValueError("null normalized Binance candle data")
        t=np.asarray(table["ts_ns"].to_numpy())
        a=np.column_stack([table[k].to_numpy() for k in COLUMNS]).astype(float)
        _validate_bars(t,a)
        day_start=int(datetime.combine(d,datetime.min.time(),tzinfo=timezone.utc).timestamp())*NS
        if not len(t) or t[0]<day_start or t[-1]>=day_start+86400*NS:
            raise ValueError("archive day identity mismatch")
        used[relative]=expected
        return t,a
    output=[]
    names=None
    coverage=Counter()
    for i,row in enumerate(rows):
        cutoff=int(row.checkpoint_ts_ns)
        if row.features["seconds_remaining"]!=480.:
            raise ValueError("not an eight-minute checkpoint")
        d0=datetime.fromtimestamp((cutoff-300*NS)//NS,timezone.utc).date()
        d1=datetime.fromtimestamp((cutoff-NS)//NS,timezone.utc).date()
        pieces=[]
        d=d0
        while d<=d1:
            t,a=day(d)
            lo=np.searchsorted(t,cutoff-300*NS,side="left")
            hi=np.searchsorted(t,cutoff-NS,side="right")
            pieces.append((t[lo:hi],a[lo:hi]))
            d+=timedelta(days=1)
        t=np.concatenate([p[0] for p in pieces])
        a=np.concatenate([p[1] for p in pieces],axis=0)
        values=micro_features(t,a,cutoff)
        if names is None:
            names=tuple(values)
        output.append([values[k] for k in names])
        cov=values["w300_coverage"]
        coverage["complete" if cov==1 else "partial" if cov>0 else "empty"]+=1
        if (i+1)%3000==0:
            print(f"V12: extracted {i+1}/{len(rows)} markets, {len(used)} verified archive days",file=sys.stderr,flush=True)
    return np.asarray(output,dtype=np.float32),names,dict(archive_days=len(used),coverage_300s=dict(coverage),
                 candle_completion_boundary="opening_timestamp_plus_one_second",
                 actual_network_receipt_verified=False)


def _variants(x,m,names):
    x,m=np.asarray(x,dtype=float),np.asarray(m,dtype=float)
    if (x.ndim!=2 or m.shape!=(len(x),len(names)) or len(set(names))!=len(names)
        or not np.isfinite(x).all() or not np.isfinite(m).all()):
        raise ValueError("invalid paired features")
    price=[i for i,k in enumerate(names) if k.split("_",1)[1] in (*PRICE,*QUALITY)]
    flow=[i for i,k in enumerate(names) if k.split("_",1)[1] in (*FLOW,*QUALITY)]
    if not price or not flow:
        raise ValueError("missing microstructure feature groups")
    return dict(binary_xgb=x,micro_price=np.column_stack((x,m[:,price])),
                micro_flow=np.column_stack((x,m[:,flow])),
                micro_full=np.column_stack((x,m)),micro_only=m)


def _fit(v,y,enc,tune,cal,gate,*,rounds,threads,device):
    from sklearn.linear_model import LogisticRegression
    from xgboost import XGBClassifier,build_info
    if device=="cuda" and not build_info().get("USE_CUDA",False):
        raise ValueError("CUDA XGBoost build is required for --device cuda")
    params=dict(n_estimators=rounds,max_depth=4,learning_rate=.035,min_child_weight=20,
                reg_lambda=12.,subsample=.85,colsample_bytree=.85,tree_method="hist",
                n_jobs=threads,random_state=SEED,eval_metric="logloss",device=device)
    models={}
    calibrators={}
    thresholds={}
    trials={}
    for name,a in v.items():
        model=XGBClassifier(**params).fit(a[enc],y[enc])
        actual=json.loads(model.get_booster().save_config())["learner"]["generic_param"]["device"]
        if device=="cuda" and not actual.startswith("cuda"):
            raise ValueError("XGBoost silently fell back to CPU; refusing GPU claim")
        models[name]=model
        p=model.predict_proba(a[tune])[:,1]
        trials[name]=float(np.mean((p-y[tune])**2))
        cp=model.predict_proba(a[cal])[:,1]
        lr=LogisticRegression(max_iter=500).fit(_logit(cp).reshape(-1,1),y[cal])
        calibrators[name]=lr
        gp=lr.predict_proba(_logit(model.predict_proba(a[gate])[:,1]).reshape(-1,1))[:,1]
        thresholds[name]=choose_gate(y[gate],gp)["threshold"]
    selected=min(trials,key=lambda k:(trials[k],k!="binary_xgb",k))
    thresholds["tuned_micro"]=thresholds[selected]
    return models,calibrators,thresholds,selected,trials


def _score(stage,v,idx):
    models,calibrators,_,selected,_=stage
    values={k:calibrators[k].predict_proba(_logit(model.predict_proba(v[k][idx])[:,1]).reshape(-1,1))[:,1]
            for k,model in models.items()}
    values["tuned_micro"]=values[selected]
    return values


def run_experiment(x,y,m,names,*,rounds=160,threads=4,device="cpu"):
    y=np.asarray(y)
    v=_variants(x,m,names)
    if y.shape!=(len(x),) or not np.isin(y,[0,1]).all() or min(rounds,threads)<1 or device not in ("cpu","cuda"):
        raise ValueError("invalid outcomes or settings")
    pooled={}
    labels=[]
    reports=[]
    for enc,tune,cal,val in research_folds(len(y)):
        calibration,gate=split_calibration(cal)
        print(f"V12: fold {len(reports)+1}/3",file=sys.stderr,flush=True)
        stage=_fit(v,y,enc,tune,calibration,gate,rounds=rounds,threads=threads,device=device)
        values=_score(stage,v,val)
        for k,p in values.items():
            pooled.setdefault(k,[]).extend(p)
        labels.extend(y[val])
        reports.append(dict(fit=len(enc),tuning=len(tune),calibration=len(calibration),
                            gate=len(gate),validation=len(val),selected=stage[3],tuning_brier=stage[4],
                            thresholds=stage[2],metrics={k:_metrics(y[val],p) for k,p in values.items()},
                            gate_metrics={k:gate_metrics(y[val],p,stage[2][k]) for k,p in values.items()}))
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,
                evaluated_markets=len(labels),folds=reports,
                **_summaries(np.asarray(labels),{k:np.asarray(p) for k,p in pooled.items()},"binary_xgb"))


def load_rows(root,frozen):
    # V11 already implements the exact consumed-cohort/provenance check.
    # Read the final checkpoint directly rather than loading seven sequences.
    import pyarrow.parquet as pq
    from .training import _verified_dataset_metadata,_metadata_groups,_previous_lockbox_end_ts_ns,_table_to_rows,_group
    from .leakage import audit_dataset_rows
    from .xgb_v5_historical import development_count
    path,_,_,names,hashes=_verified_dataset_metadata(root)
    m=frozen.metadata
    groups=_metadata_groups(path)
    end=_previous_lockbox_end_ts_ns(root)
    if (end is None or hashes["derived/features.parquet"]!=m["dataset_sha256"]
        or list(names)!=m["feature_names"] or max(g[2] for g in groups)+900*NS!=m["trained_through_ns"]):
        raise ValueError("exact frozen dataset cannot be verified")
    allowed={g[0] for g in groups if g[2]<=end}
    if not allowed:
        raise ValueError("no consumed history")
    cutoff=max(g[2] for g in groups if g[0] in allowed)
    if any(g[1]<=cutoff for g in groups if g[0] not in allowed):
        raise ValueError("consumed/protected group overlap")
    cols=["market_ticker","market_date","split_group_id","checkpoint_ts_ns","label_yes",*names]
    cols.extend(k for k in pq.read_schema(path).names if k.startswith("source_ts__"))
    table=pq.read_table(path,columns=cols,filters=[("checkpoint_ts_ns","<=",cutoff),("seconds_remaining","=",480.)])
    rows=sorted((r for r in _table_to_rows(table,names) if _group(r) in allowed),key=lambda r:r.checkpoint_ts_ns)
    n=development_count(m)
    if (len(rows)<=n or len({_group(r) for r in rows})!=len(rows) or not audit_dataset_rows(rows).passed
        or any(a.checkpoint_ts_ns>=b.checkpoint_ts_ns for a,b in zip(rows,rows[1:]))):
        raise ValueError("invalid historical cohort")
    return rows,n,names,hashes


def run(root,*,rounds=160,threads=4,device="cpu"):
    from .live import load_default_bundle
    from .evaluate import _predict_bundle_candidate,_holdout_executor
    if min(rounds,threads)<1 or device not in ("cpu","cuda"):
        raise ValueError("invalid training settings")
    if device=="cuda":
        from xgboost import build_info
        if not build_info().get("USE_CUDA",False):
            raise ValueError("CUDA XGBoost build is required; use --device cpu or install the research-gpu build")
    root=Path(root).resolve()
    frozen=load_frozen(root/FILENAME)
    bundle=load_default_bundle(root)
    rows,n,names,hashes=load_rows(root,frozen)
    print(f"V12: extracting one-second features for {len(rows)} verified markets",file=sys.stderr,flush=True)
    m,mnames,audit=load_micro(root,rows,hashes)
    x=np.asarray([[r.features[k] for k in names] for r in rows])
    y=np.asarray([r.label_yes for r in rows])
    development=run_experiment(x[:n],y[:n],m[:n],mnames,rounds=rounds,threads=threads,device=device)
    v=_variants(x,m,mnames)
    w=n//10
    enc=np.arange(n-3*w-4)
    tune=np.arange(n-3*w,n-2*w-4)
    cal,gate=split_calibration(np.arange(n-2*w,n))
    print("V12: final refit and incumbent replay",file=sys.stderr,flush=True)
    stage=_fit(v,y,enc,tune,cal,gate,rounds=rounds,threads=threads,device=device)
    tail=rows[n:]
    with _holdout_executor() as executor:
        q=np.asarray(_predict_bundle_candidate(bundle,tail,structural_executor=executor,gpu_backends={}))
    values=_score(stage,v,np.arange(n,len(y)))
    values.update(incumbent=q,v5=replay_frozen(frozen,tail))
    history=dict(**_summaries(y[n:],values,"incumbent"),scored_markets=len(tail),
                 frozen_gate={k:gate_metrics(y[n:],values[k],t) for k,t in stage[2].items()},live_fusion_replayed=False)
    mask=np.asarray([r.checkpoint_ts_ns>bundle.boundaries.calibration_end_ts_ns for r in tail])
    if mask.any():
        history["after_incumbent_calibration"]=_summaries(y[n:][mask],{k:p[mask] for k,p in values.items()},"incumbent")
    return dict(status="HISTORICAL_RESEARCH_ONLY",production_changed=False,promotion_allowed=False,
                protected_lockbox_used=False,device=device,rounds=rounds,development_markets=n,
                micro_feature_count=len(mnames),micro_feature_names=list(mnames),archive_audit=audit,
                development=development,final_selected=stage[3],final_tuning_brier=stage[4],
                reserved_history=history,saved_live_history=dict(status="NOT_REPLAYED",
                  reason="No verified contemporaneous one-second source receipt archive for saved live cohort"),
                dataset_sha256=frozen.metadata["dataset_sha256"],v5_sha256=frozen.metadata["sha256"],
                incumbent_sha256=bundle.bundle_sha256)


def main():
    from .config import BootstrapSettings
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--rounds",type=int,default=160)
    parser.add_argument("--threads",type=int,default=4)
    parser.add_argument("--device",choices=("cpu","cuda"),default="cpu")
    args=parser.parse_args()
    print(json.dumps(run(args.root,rounds=args.rounds,threads=args.threads,device=args.device),indent=2,allow_nan=False))


if __name__=="__main__":
    main()
