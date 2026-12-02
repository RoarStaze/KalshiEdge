"""V19: derivatives positioning, reference prices, and release-lag sensitivity."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date,datetime,timedelta,timezone
import io
import json
from pathlib import Path
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request,urlopen
import zipfile

import numpy as np

from .platonic import _metrics,research_folds
from .xgb_v4 import split_calibration,gate_metrics
from .xgb_v5 import FILENAME,load_frozen
from .xgb_v5_historical import replay_frozen
from .xgb_v8 import _summaries
from .xgb_v12 import load_rows
from .xgb_v18 import (NS,MINUTE,BASE,MAX_ZIP,MAX_CSV,_day,_ns,verify_checksum,
                      archive_requests,load_external,_fit,_score)

METRIC_COLUMNS=("sum_open_interest","sum_open_interest_value",
    "count_toptrader_long_short_ratio","sum_toptrader_long_short_ratio",
    "count_long_short_ratio","sum_taker_long_short_vol_ratio")
SHORT_NAMES=("oi","oi_value","top_accounts","top_positions","all_accounts","taker_ratio")
MAX_REQUESTS=1200
MAX_BYTES=192*1024*1024
WORKERS=4
MIN_REQUEST_INTERVAL=.25
METRIC_LAG=6
STRESS_LAG=11


def _csv_rows(raw,name):
    if len(raw)>MAX_ZIP:
        raise ValueError("oversized archive")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        members=z.infolist()
        if (len(members)!=1 or members[0].filename!=name[:-4]+".csv"
                or members[0].file_size>MAX_CSV):
            raise ValueError("unexpected archive member or size")
        with z.open(members[0]) as binary,io.TextIOWrapper(binary,encoding="utf-8-sig",newline="") as stream:
            yield from csv.reader(stream)


def _metric_value(value):
    if not value.strip() or value.strip().lower() in ("nan","null","none"):
        return np.nan
    v=float(value)
    return v if np.isfinite(v) and v>0 else np.nan


def parse_metrics(raw,name,day):
    rows=iter(_csv_rows(raw,name))
    header=next(rows,[])
    expected=("create_time","symbol",*METRIC_COLUMNS)
    if tuple(header)!=expected:
        raise ValueError("unexpected metrics CSV header")
    t=[]
    a=[]
    for row in rows:
        if len(row)!=len(expected) or row[1]!="BTCUSDT":
            raise ValueError("metrics symbol or schema mismatch")
        dt=datetime.fromisoformat(row[0])
        if dt.tzinfo is None:
            dt=dt.replace(tzinfo=timezone.utc)
        ts=int(dt.timestamp()*NS)
        # Both documented-in-issue labeling patterns include midnight at one edge.
        if not _ns(day)<=ts<=_ns(day+timedelta(days=1)):
            raise ValueError("metrics date mismatch")
        t.append(ts)
        a.append([_metric_value(v) for v in row[2:]])
    timestamps=np.asarray(t,dtype=np.int64)
    values=np.asarray(a,dtype=float).reshape(-1,len(METRIC_COLUMNS))
    if not len(timestamps):
        print(f"V19: {name}: verified header-only archive; no observations",file=sys.stderr,flush=True)
        return timestamps,values
    if np.any(np.diff(timestamps)<=0):
        print(f"V19: {name}: normalizing unordered/duplicate timestamps; retain all records for global conflict audit",file=sys.stderr,flush=True)
    # Keep all duplicate rows until merge_metrics can compare them across
    # both this file and neighboring files. Never choose last/first on conflict.
    order=np.argsort(timestamps,kind="stable")
    return timestamps[order],values[order]


def merge_metrics(parts):
    if not parts:
        raise ValueError("no verified metrics archives")
    t=np.concatenate([p[0] for p in parts])
    a=np.concatenate([p[1] for p in parts])
    order=np.argsort(t,kind="stable")
    t,a=t[order],a[order]
    unique,starts,counts=np.unique(t,return_index=True,return_counts=True)
    keep=[]
    conflicts=duplicates=0
    for start,count in zip(starts,counts):
        if count==1:
            keep.append(start)
        elif all(np.array_equal(a[start],a[j],equal_nan=True) for j in range(start+1,start+count)):
            keep.append(start)
            duplicates+=1
        else:
            conflicts+=1
    if not keep:
        raise ValueError("no unambiguous positioning timestamps")
    return t[keep],a[keep],dict(conflicting_timestamps=conflicts,identical_duplicate_timestamps=duplicates)


def positioning_features(t,a,cutoff,*,lag_minutes=METRIC_LAG):
    if lag_minutes<METRIC_LAG:
        raise ValueError("unsafe positioning lag")
    boundary=int(cutoff)-lag_minutes*MINUTE
    j=int(np.searchsorted(t,boundary,side="right"))-1
    present=j>=0 and boundary-int(t[j])<=15*MINUTE
    d={"positioning_available":float(present),
       "positioning_age_minutes":float((cutoff-int(t[j]))/MINUTE) if present else 0.}
    for k,name in enumerate(SHORT_NAMES):
        valid=present and np.isfinite(a[j,k]) and a[j,k]>0
        level=float(np.log(a[j,k])) if valid else 0.
        d[name+"_available"]=float(valid)
        d[name+"_log_level"]=level
        for lag in (5,15,30,60):
            target=int(t[j])-lag*MINUTE if present else 0
            h=int(np.searchsorted(t,target,side="right"))-1 if present else -1
            # A <=2s timestamp tolerance permits observed clock jitter but no
            # future lookup and no silent substitution of a missing interval.
            ok=valid and h>=0 and target-int(t[h])<=2*NS and np.isfinite(a[h,k]) and a[h,k]>0
            d[f"{name}_change_{lag}m"]=level-float(np.log(a[h,k])) if ok else 0.
            d[f"{name}_change_{lag}m_available"]=float(ok)
    return np.asarray(list(d.values()),dtype=float),tuple(d)


def _millis(raw):
    v=int(raw)
    if not 10**12<=v<10**13:
        raise ValueError("unexpected futures timestamp unit")
    return v*1_000_000


def parse_reference(raw,name,start,end,*,signed=False):
    t=[]
    a=[]
    for n,row in enumerate(_csv_rows(raw,name)):
        if n==0 and row and row[0].strip().lower().replace(" ","_")=="open_time":
            continue
        if len(row)!=12:
            raise ValueError("reference candle schema mismatch")
        opened,closed=_millis(row[0]),_millis(row[6])
        completion=closed+1_000_000
        if opened%MINUTE or completion!=opened+MINUTE or not _ns(start)<=opened<_ns(end):
            raise ValueError("invalid reference candle timestamp")
        o,h,l,c=map(float,row[1:5])
        if not np.isfinite([o,h,l,c]).all() or h<max(o,l,c) or l>min(o,h,c) or (not signed and min(o,h,l,c)<=0):
            raise ValueError("invalid reference OHLC")
        t.append(completion)
        a.append((o,h,l,c))
    if not t or np.any(np.diff(t)<=0):
        raise ValueError("empty or unsorted reference series")
    return np.asarray(t,dtype=np.int64),np.asarray(a,dtype=float)


def parse_funding(raw,name,start,end):
    rows=iter(_csv_rows(raw,name))
    if next(rows,[])!=["calc_time","funding_interval_hours","last_funding_rate"]:
        raise ValueError("unexpected funding CSV header")
    t=[]
    a=[]
    for row in rows:
        if len(row)!=3:
            raise ValueError("invalid funding row")
        ts=_millis(row[0])
        hours,rate=map(float,row[1:])
        if not _ns(start)<=ts<_ns(end) or not np.isfinite([hours,rate]).all() or not 0<hours<=24:
            raise ValueError("invalid funding timestamp or value")
        t.append(ts)
        a.append((hours,rate))
    if not t or np.any(np.diff(t)<=0):
        raise ValueError("empty or unsorted funding series")
    return np.asarray(t,dtype=np.int64),np.asarray(a,dtype=float)


def _exact_window(series,cutoff):
    t,a=series
    last=((int(cutoff)-NS)//MINUTE)*MINUTE
    grid=last-np.arange(59,-1,-1,dtype=np.int64)*MINUTE
    out=np.zeros((60,4))
    valid=np.zeros(60,dtype=bool)
    if len(t):
        pos=np.searchsorted(t,grid)
        safe=np.minimum(pos,len(t)-1)
        valid=(pos<len(t))&(t[safe]==grid)
        out[valid]=a[safe[valid]]
    return out,valid


def reference_features(mark,index,premium,cutoff):
    m,mv=_exact_window(mark,cutoff)
    i,iv=_exact_window(index,cutoff)
    p,pv=_exact_window(premium,cutoff)
    d={}
    for w in (1,5,15,30,60):
        mm,ii,pp=m[-w:],i[-w:],p[-w:]
        vm,vi,vp=mv[-w:],iv[-w:],pv[-w:]
        joint=vm&vi
        basis=np.log(mm[joint,3]/ii[joint,3])*10000
        prem=pp[vp,3]*10000
        values=dict(mark_coverage=float(vm.mean()),index_coverage=float(vi.mean()),
            premium_coverage=float(vp.mean()),paired_coverage=float(joint.mean()),
            paired_last_available=float(joint[-1]),premium_last_available=float(vp[-1]),
            mark_index_last_bps=float(np.log(mm[-1,3]/ii[-1,3])*10000) if joint[-1] else 0.,
            mark_index_mean_bps=float(basis.mean()) if len(basis) else 0.,
            mark_index_std_bps=float(basis.std()) if len(basis) else 0.,
            mark_index_change_bps=float(basis[-1]-basis[0]) if joint.all() else 0.,
            index_return_bps=float(np.log(ii[-1,3]/ii[0,0])*10000) if vi.all() else 0.,
            mark_return_bps=float(np.log(mm[-1,3]/mm[0,0])*10000) if vm.all() else 0.,
            premium_last_bps=float(pp[-1,3]*10000) if vp[-1] else 0.,
            premium_mean_bps=float(prem.mean()) if len(prem) else 0.,
            premium_std_bps=float(prem.std()) if len(prem) else 0.,
            premium_change_bps=float(prem[-1]-prem[0]) if vp.all() else 0.)
        d.update({f"w{w}_{k}":v for k,v in values.items()})
    return np.asarray(list(d.values()),dtype=float),tuple(d)


def funding_features(t,a,cutoff):
    j=int(np.searchsorted(t,int(cutoff)-MINUTE,side="right"))-1
    valid=j>=0 and int(cutoff)-int(t[j])<=24*60*MINUTE
    d=dict(funding_available=float(valid),
           funding_rate_bps=float(a[j,1]*10000) if valid else 0.,
           funding_interval_hours=float(a[j,0]) if valid else 0.,
           funding_age_minutes=float((cutoff-int(t[j]))/MINUTE) if valid else 0.)
    return np.asarray(list(d.values()),dtype=float),tuple(d)


class Cache:
    """Bounded concurrent public archive reader with verified resumable cache."""
    def __init__(self,root,*,offline):
        self.root=Path(root)
        self.offline=offline
        self.requests=0
        self.bytes=0
        self.reserved=0
        self.last=0.
        self.lock=threading.Lock()
        self.files={}
        self.missing=set()

    def fetch(self,url,limit):
        if self.offline:
            raise FileNotFoundError(url)
        with self.lock:
            if self.requests>=MAX_REQUESTS or self.bytes+self.reserved+limit>MAX_BYTES:
                raise ValueError("V19 download budget exhausted")
            self.requests+=1
            self.reserved+=limit
            wait=max(0.,self.last+MIN_REQUEST_INTERVAL-time.monotonic())
            if wait:
                time.sleep(wait)
            self.last=time.monotonic()
        raw=b""
        try:
            with urlopen(Request(url,headers={"User-Agent":"KalshiEdge-research/19"}),timeout=20) as response:
                raw=response.read(limit+1)
            if len(raw)>limit:
                raise ValueError("archive size budget exceeded")
            return raw
        finally:
            with self.lock:
                self.bytes+=len(raw)
                self.reserved-=limit

    def load(self,relative,parser):
        path=self.root/relative
        check=path.with_name(path.name+".CHECKSUM")
        cached=path.exists() and check.exists()
        if cached:
            if path.stat().st_size>MAX_ZIP or check.stat().st_size>1024:
                raise ValueError("oversized cached archive")
            raw,checksum=path.read_bytes(),check.read_bytes()
        else:
            try:
                checksum=self.fetch(BASE+"/"+relative+".CHECKSUM",1024)
                raw=self.fetch(BASE+"/"+relative,MAX_ZIP)
            except (HTTPError,FileNotFoundError) as exc:
                if isinstance(exc,HTTPError) and exc.code!=404:
                    raise
                with self.lock:
                    self.missing.add(relative)
                return None
        sha=verify_checksum(raw,checksum,path.name)
        try:
            t,a=parser(raw,path.name)
        except (ValueError,TypeError,zipfile.BadZipFile) as exc:
            raise ValueError(f"invalid verified archive {relative}: {exc}") from exc
        if not cached:
            path.parent.mkdir(parents=True,exist_ok=True)
            for dest,value in ((path,raw),(check,checksum)):
                temp=dest.with_name(dest.name+".part")
                temp.write_bytes(value)
                temp.replace(dest)
        with self.lock:
            self.files[relative]=dict(sha256=sha,rows=len(t))
        return t,a


def _combine(parts,width):
    parts=[p for p in parts if p is not None]
    if not parts:
        return np.empty(0,dtype=np.int64),np.empty((0,width))
    t=np.concatenate([p[0] for p in parts])
    a=np.concatenate([p[1] for p in parts])
    if np.any(np.diff(t)<=0):
        raise ValueError("overlapping source periods")
    return t,a


def load_positioning(root,t,*,offline=False):
    cache=Cache(Path(root)/"research/480_xgb_v19/archives",offline=offline)
    days=[]
    start=_day(t[0]-120*MINUTE)
    end=_day(t[-1])
    while start<=end:
        days.append(start)
        start+=timedelta(days=1)
    if len(days)>730:
        raise ValueError("metrics history exceeds two-year budget")

    def day(d):
        relative=f"futures/um/daily/metrics/BTCUSDT/BTCUSDT-metrics-{d.isoformat()}.zip"
        return cache.load(relative,lambda raw,name:parse_metrics(raw,name,d))

    parts=[]
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for j,result in enumerate(pool.map(day,days)):
            if result is not None:
                parts.append(result)
            if (j+1)%25==0 or j+1==len(days):
                print(f"V19: positioning {j+1}/{len(days)} days, {len(parts)} verified",file=sys.stderr,flush=True)
    mt,ma,duplicates=merge_metrics(parts)

    def reference(kind):
        output=[]
        for month,ds in archive_requests(t):
            first=ds[0].replace(day=1)
            last=(first.replace(day=28)+timedelta(days=4)).replace(day=1)
            relative=f"futures/um/monthly/{kind}/BTCUSDT/1m/BTCUSDT-1m-{month}.zip"
            result=cache.load(relative,lambda raw,name:parse_reference(raw,name,first,last,signed=kind=="premiumIndexKlines"))
            if result is None:
                for d in ds:
                    relative=f"futures/um/daily/{kind}/BTCUSDT/1m/BTCUSDT-1m-{d.isoformat()}.zip"
                    output.append(cache.load(relative,lambda raw,name:parse_reference(raw,name,d,d+timedelta(days=1),signed=kind=="premiumIndexKlines")))
            else:
                output.append(result)
        series=_combine(output,4)
        print(f"V19: {kind}: {len(series[0])} verified minutes",file=sys.stderr,flush=True)
        return series

    mark,index,premium=(reference(k) for k in ("markPriceKlines","indexPriceKlines","premiumIndexKlines"))
    funding=[]
    # A day of additional history supports the initial funding as-of lookup.
    ft=np.unique(np.r_[t[0]-24*60*MINUTE,t])
    for month,ds in archive_requests(ft):
        first=ds[0].replace(day=1)
        last=(first.replace(day=28)+timedelta(days=4)).replace(day=1)
        relative=f"futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-{month}.zip"
        funding.append(cache.load(relative,lambda raw,name:parse_funding(raw,name,first,last)))
    ftime,fdata=_combine(funding,2)
    print(f"V19: funding: {len(ftime)} verified observations",file=sys.stderr,flush=True)
    p,r,d=[],[],[]
    for j,cutoff in enumerate(t):
        a,pnames=positioning_features(mt,ma,cutoff,lag_minutes=METRIC_LAG)
        b,_=positioning_features(mt,ma,cutoff,lag_minutes=STRESS_LAG)
        c,rnames=reference_features(mark,index,premium,cutoff)
        e,enames=funding_features(ftime,fdata,cutoff)
        p.append(a)
        d.append(b)
        r.append(np.r_[c,e])
        if (j+1)%5000==0:
            print(f"V19: aligned {j+1}/{len(t)} markets",file=sys.stderr,flush=True)
    p,r,d=(np.asarray(a) for a in (p,r,d))
    return p,r,d,pnames,(*rnames,*enames),dict(archives=cache.files,missing_archives=sorted(cache.missing),
        download_requests=cache.requests,download_bytes=cache.bytes,metrics_days=sum(bool(len(p[0])) for p in parts),
        empty_metrics_days=sum(not len(p[0]) for p in parts),
        metrics_rows=len(mt),funding_rows=len(ftime),mark_minutes=len(mark[0]),index_minutes=len(index[0]),
        premium_minutes=len(premium[0]),**duplicates,positioning_lag_minutes=METRIC_LAG,
        stress_lag_minutes=STRESS_LAG,actual_network_receipt_verified=False)


def _variants(x,f,p,r,d):
    x,f,p,r,d=(np.asarray(a,dtype=float) for a in (x,f,p,r,d))
    if any(a.ndim!=2 or len(a)!=len(x) or not np.isfinite(a).all() for a in (x,f,p,r,d)):
        raise ValueError("invalid V19 feature matrices")
    base=np.column_stack((x,f))
    full=np.column_stack((base,p,r))
    return dict(snapshot_xgb=x,v18_futures_xgb=base,positioning_xgb=np.column_stack((base,p)),
        reference_xgb=np.column_stack((base,r)),full_xgb=full,
        delayed_full_xgb=np.column_stack((base,d,r)),full_logistic=full)


def benchmark(x,y,f,p,r,d,*,rounds=160,threads=4,device="cpu"):
    y=np.asarray(y)
    v=_variants(x,f,p,r,d)
    if y.shape!=(len(x),) or not np.isin(y,[0,1]).all() or min(rounds,threads)<1 or device not in ("cpu","cuda"):
        raise ValueError("invalid V19 settings")
    pooled={}
    labels=[]
    folds=[]
    for enc,tune,cal,val in research_folds(len(y)):
        c,g=split_calibration(cal)
        print(f"V19: fold {len(folds)+1}/3",file=sys.stderr,flush=True)
        stage=_fit(v,y,enc,tune,c,g,rounds=rounds,threads=threads,device=device)
        values=_score(stage,v,val,threads)
        for k,prob in values.items():
            pooled.setdefault(k,[]).extend(prob)
        labels.extend(y[val])
        folds.append(dict(fit=len(enc),tuning=len(tune),calibration=len(c),gate=len(g),
            validation=len(val),selected=stage[3],tuning_brier=stage[4],training_devices=stage[5],
            thresholds=stage[2],metrics={k:_metrics(y[val],prob) for k,prob in values.items()},
            gate_metrics={k:gate_metrics(y[val],prob,stage[2][k]) for k,prob in values.items()}))
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,
        evaluated_markets=len(labels),folds=folds,
        **_summaries(np.asarray(labels),{k:np.asarray(a) for k,a in pooled.items()},"v18_futures_xgb"))


def run(root,*,rounds=160,threads=4,device="cpu",offline=False):
    from .live import load_default_bundle
    from .evaluate import _predict_bundle_candidate,_holdout_executor
    if min(rounds,threads)<1 or device not in ("cpu","cuda"):
        raise ValueError("invalid training settings")
    if device=="cuda":
        from xgboost import build_info
        if not build_info().get("USE_CUDA",False):
            raise ValueError("CUDA-enabled XGBoost required")
    root=Path(root).resolve()
    frozen=load_frozen(root/FILENAME)
    bundle=load_default_bundle(root)
    rows,n,names,_=load_rows(root,frozen)
    t=np.asarray([row.checkpoint_ts_ns for row in rows],dtype=np.int64)
    print("V19: reuse V18 archive cache (offline)",file=sys.stderr,flush=True)
    _,f,_,_,v18audit=load_external(root,t,offline=True)
    p,r,d,pnames,rnames,audit=load_positioning(root,t,offline=offline)
    def coverage(sl):
        return {k:float(np.mean(a[sl,j]>0)) for a,keys in ((p,pnames),(r,rnames))
                for j,k in enumerate(keys) if k in ("positioning_available","oi_available","w15_paired_coverage",
                       "w15_premium_coverage","funding_available")}
    audit["development_coverage"]=coverage(slice(None,n))
    audit["reserved_coverage"]=coverage(slice(n,None))
    print("V19 source coverage: "+json.dumps({k:audit[k] for k in ("development_coverage","reserved_coverage")}),file=sys.stderr,flush=True)
    if min(audit[k]["oi_available"] for k in ("development_coverage","reserved_coverage"))<.90:
        raise ValueError("positioning coverage below 90% on original cohort; no benchmark")
    if min(audit[k]["w15_paired_coverage"] for k in ("development_coverage","reserved_coverage"))<.90:
        raise ValueError("mark/index coverage below 90% on original cohort; no benchmark")
    x=np.asarray([[row.features[k] for k in names] for row in rows])
    y=np.asarray([row.label_yes for row in rows])
    development=benchmark(x[:n],y[:n],f[:n],p[:n],r[:n],d[:n],rounds=rounds,threads=threads,device=device)
    v=_variants(x,f,p,r,d)
    w=n//10
    enc=np.arange(n-3*w-4)
    tune=np.arange(n-3*w,n-2*w-4)
    c,g=split_calibration(np.arange(n-2*w,n))
    print("V19: final refit and actual incumbent replay",file=sys.stderr,flush=True)
    stage=_fit(v,y,enc,tune,c,g,rounds=rounds,threads=threads,device=device)
    tail=rows[n:]
    with _holdout_executor() as executor:
        q=np.asarray(_predict_bundle_candidate(bundle,tail,structural_executor=executor,gpu_backends={}))
    values=_score(stage,v,np.arange(n,len(y)),threads)
    values.update(incumbent=q,v5=np.asarray(replay_frozen(frozen,tail)))
    history=dict(**_summaries(y[n:],values,"incumbent"),scored_markets=len(tail),
        frozen_gate={k:gate_metrics(y[n:],values[k],th) for k,th in stage[2].items()},live_fusion_replayed=False)
    mask=np.asarray([row.checkpoint_ts_ns>bundle.boundaries.calibration_end_ts_ns for row in tail])
    if mask.any():
        history["after_incumbent_calibration"]=_summaries(y[n:][mask],{k:a[mask] for k,a in values.items()},"incumbent")
    return dict(status="HISTORICAL_RESEARCH_ONLY",promotion_allowed=False,production_changed=False,
        protected_lockbox_used=False,device=device,development_markets=n,archive_audit=audit,v18_archive_audit=v18audit,
        positioning_features=list(pnames),reference_features=list(rnames),
        development=development,final_selected=stage[3],final_tuning_brier=stage[4],
        final_training_devices=stage[5],reserved_history=history,
        saved_live_history=dict(status="NOT_REPLAYED",reason="No verified live positioning/reference-price receipt evidence"),
        dataset_sha256=frozen.metadata["dataset_sha256"],v5_sha256=frozen.metadata["sha256"],
        incumbent_sha256=bundle.bundle_sha256)


def main():
    from .config import BootstrapSettings
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--rounds",type=int,default=160)
    parser.add_argument("--threads",type=int,default=4)
    parser.add_argument("--device",choices=("cpu","cuda"),default="cpu")
    parser.add_argument("--offline",action="store_true")
    args=parser.parse_args()
    print(json.dumps(run(args.root,rounds=args.rounds,threads=args.threads,device=args.device,offline=args.offline),
                     indent=2,allow_nan=False))


if __name__=="__main__":
    main()
