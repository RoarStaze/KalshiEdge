"""V18: aligned external spot and perpetual-futures price and flow intelligence."""
from __future__ import annotations

import argparse
import csv
from datetime import date,datetime,timedelta,timezone
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request,urlopen
import zipfile

import numpy as np

from .platonic import _logit,_metrics,research_folds
from .xgb_v4 import split_calibration,choose_gate,gate_metrics
from .xgb_v5 import FILENAME,load_frozen
from .xgb_v5_historical import replay_frozen
from .xgb_v8 import _summaries
from .xgb_v12 import load_rows
from .xgb_v15 import _Tree,_Model

NS=1_000_000_000
MINUTE=60*NS
WINDOWS=(1,3,5,15,30,60)
BASE="https://data.binance.vision/data"
MAX_ZIP=16*1024*1024
MAX_CSV=32*1024*1024
MAX_BYTES=256*1024*1024
MAX_REQUESTS=240
RELEASE=NS


def _day(ns):
    return datetime.fromtimestamp(int(ns)//NS,timezone.utc).date()


def _ns(d):
    return int(datetime.combine(d,datetime.min.time(),tzinfo=timezone.utc).timestamp())*NS


def archive_requests(t):
    t=np.asarray(t)
    if t.ndim!=1 or not len(t) or not np.issubdtype(t.dtype,np.integer) or np.any(np.diff(t)<=0):
        raise ValueError("invalid chronological cutoff timestamps")
    first=_day(t[0]-61*MINUTE)
    last=_day(t[-1]-RELEASE)
    if (last-first).days>730:
        raise ValueError("archive request exceeds bounded two-year span")
    months={}
    while first<=last:
        months.setdefault(first.strftime("%Y-%m"),[]).append(first)
        first+=timedelta(days=1)
    return list(months.items())


def verify_checksum(raw,checksum,name):
    try:
        fields=checksum.decode("ascii").strip().split()
    except UnicodeError as e:
        raise ValueError("invalid checksum encoding") from e
    if (len(fields)!=2 or not re.fullmatch(r"[0-9a-fA-F]{64}",fields[0])
        or fields[1].lstrip("*")!=name):
        raise ValueError("checksum identity mismatch")
    actual=hashlib.sha256(raw).hexdigest()
    if actual!=fields[0].lower():
        raise ValueError("archive SHA256 mismatch")
    return actual


def parse_archive(raw,name,start,end):
    """Normalize millisecond/microsecond exchange timestamps to completion ns."""
    if len(raw)>MAX_ZIP or not start<end:
        raise ValueError("archive size or date bound invalid")
    ts=[]
    data=[]
    units=None
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        members=z.infolist()
        if len(members)!=1 or members[0].filename!=name[:-4]+".csv" or members[0].file_size>MAX_CSV:
            raise ValueError("unexpected ZIP member or size")
        with z.open(members[0]) as binary,io.TextIOWrapper(binary,encoding="utf-8-sig",newline="") as stream:
            for i,row in enumerate(csv.reader(stream)):
                if i==0 and row and row[0].strip().lower().replace(" ","_")=="open_time":
                    continue
                if len(row)!=12:
                    raise ValueError("invalid candle CSV schema")
                opened,closed=int(row[0]),int(row[6])
                unit=1000 if 10**12<=opened<10**13 else 1000000 if 10**15<=opened<10**16 else None
                if unit is None or (units is not None and unit!=units):
                    raise ValueError("unexpected or mixed timestamp units")
                units=unit
                if opened%(60*unit) or closed!=opened+60*unit-1:
                    raise ValueError("candle duration or timestamp grid mismatch")
                completion=(closed+1)*(NS//unit)
                if completion-MINUTE<_ns(start) or completion>_ns(end):
                    raise ValueError("archive date identity mismatch")
                if ts and completion<=ts[-1]:
                    raise ValueError("duplicate or unsorted candle")
                a=list(map(float,[row[1],row[2],row[3],row[4],row[5],row[8],row[9]]))
                o,h,l,c,vol,trades,buy=a
                if (not np.isfinite(a).all() or min(o,h,l,c)<=0 or h<max(o,c,l) or l>min(o,c,h)
                    or min(vol,trades,buy)<0 or trades!=int(trades) or buy>vol+1e-8):
                    raise ValueError("invalid OHLC or trade-flow values")
                ts.append(completion)
                data.append(a)
    if not ts:
        raise ValueError("empty archive")
    return np.asarray(ts,dtype=np.int64),np.asarray(data,dtype=float)


class ArchiveCache:
    def __init__(self,root,*,offline=False):
        self.root=Path(root)
        self.offline=offline
        self.requests=0
        self.bytes=0
        self.files={}

    def _fetch(self,url,limit):
        if self.offline:
            raise FileNotFoundError("offline cache miss: "+url)
        if self.requests>=MAX_REQUESTS or self.bytes>=MAX_BYTES:
            raise ValueError("external archive download budget exhausted")
        self.requests+=1
        time.sleep(.5)
        with urlopen(Request(url,headers={"User-Agent":"KalshiEdge-research/18"}),timeout=20) as response:
            cap=min(limit,MAX_BYTES-self.bytes)
            raw=response.read(cap+1)
        self.bytes+=len(raw)
        if len(raw)>cap:
            raise ValueError("external archive download size limit exceeded")
        return raw

    def load(self,venue,period,stamp,start,end):
        if venue not in ("spot","futures/um") or period not in ("monthly","daily"):
            raise ValueError("unsupported archive source")
        name=f"BTCUSDT-1m-{stamp}.zip"
        relative=f"{venue}/{period}/klines/BTCUSDT/1m/{name}"
        path=self.root/relative
        check=path.with_name(name+".CHECKSUM")
        if path.exists() and check.exists():
            if path.stat().st_size>MAX_ZIP or check.stat().st_size>1024:
                raise ValueError("cached archive size limit exceeded")
            raw,checksum=path.read_bytes(),check.read_bytes()
        else:
            url=f"{BASE}/{relative}"
            try:
                checksum=self._fetch(url+".CHECKSUM",1024)
                raw=self._fetch(url,MAX_ZIP)
            except HTTPError as e:
                if e.code==404 and period=="monthly":
                    return None
                raise
        sha=verify_checksum(raw,checksum,name)
        t,a=parse_archive(raw,name,start,end)
        if not (path.exists() and check.exists()):
            path.parent.mkdir(parents=True,exist_ok=True)
            for dest,value in ((path,raw),(check,checksum)):
                temp=dest.with_name(dest.name+".part")
                temp.write_bytes(value)
                temp.replace(dest)
        self.files[relative]=dict(sha256=sha,rows=len(t))
        return t,a

    def series(self,venue,requests):
        parts=[]
        for month,days in requests:
            start=days[0].replace(day=1)
            end=(start.replace(day=28)+timedelta(days=4)).replace(day=1)
            # For a partial boundary month, daily files may be cheaper, but
            # prefer a monthly archive whenever it is available.
            try:
                value=self.load(venue,"monthly",month,start,end)
            except FileNotFoundError:
                if not self.offline:
                    raise
                value=None
            if value is None:
                for d in days:
                    parts.append(self.load(venue,"daily",d.isoformat(),d,d+timedelta(days=1)))
            else:
                parts.append(value)
            print(f"V18: {venue} {month}, {len(self.files)} verified archives",file=sys.stderr,flush=True)
        t=np.concatenate([p[0] for p in parts])
        a=np.concatenate([p[1] for p in parts])
        if np.any(np.diff(t)<=0):
            raise ValueError("overlapping archive periods")
        return t,a


def _window(t,a,cutoff):
    # Exact completion grid, with a one-second margin before inference.
    last=((int(cutoff)-RELEASE)//MINUTE)*MINUTE
    expected=last-np.arange(59,-1,-1,dtype=np.int64)*MINUTE
    pos=np.searchsorted(t,expected)
    if not len(t):
        return np.zeros((60,7)),np.zeros(60,dtype=bool)
    safe=np.minimum(pos,len(t)-1)
    valid=(pos<len(t))&(t[safe]==expected)
    result=np.zeros((60,7))
    result[valid]=a[safe[valid]]
    return result,valid


def _flow(a):
    total=float(a[:,4].sum())
    return float(2*a[:,6].sum()/total-1) if total>0 else 0.


def _individual(a,v,w):
    a,v=a[-w:],v[-w:]
    b=a[v]
    complete=bool(v.all())
    return dict(coverage=float(v.mean()),last_available=float(v[-1]),
        return_bps=float(np.log(a[-1,3]/a[0,0])*10000) if complete else 0.,
        range_bps=float(np.log(b[:,1].max()/b[:,2].min())*10000) if len(b) else 0.,
        intrabar_rv_bps=float(np.sqrt(np.sum(np.log(b[:,3]/b[:,0])**2))*10000) if len(b) else 0.,
        volume_log=float(np.log1p(b[:,4].sum())),trades_log=float(np.log1p(b[:,5].sum())),
        signed_flow=_flow(b),last_flow=_flow(a[-1:]) if v[-1] else 0.)


def _pair(s,sv,f,fv,w):
    s,sv,f,fv=s[-w:],sv[-w:],f[-w:],fv[-w:]
    valid=sv&fv
    ss,ff=s[valid],f[valid]
    b=np.log(ff[:,3]/ss[:,3])*10000
    complete=bool(valid.all())
    return dict(pair_coverage=float(valid.mean()),pair_last_available=float(valid[-1]),
        basis_last_bps=float(np.log(f[-1,3]/s[-1,3])*10000) if valid[-1] else 0.,
        basis_mean_bps=float(b.mean()) if len(b) else 0.,
        basis_std_bps=float(b.std()) if len(b) else 0.,
        basis_change_bps=float(b[-1]-b[0]) if complete else 0.,
        return_divergence_bps=float(np.log((f[-1,3]/f[0,0])/(s[-1,3]/s[0,0]))*10000) if complete else 0.,
        flow_divergence=_flow(ff)-_flow(ss) if len(b) else 0.,
        volume_ratio_log=float(np.log((1+ff[:,4].sum())/(1+ss[:,4].sum()))) if len(b) else 0.)


def external_features(st,sa,ft,fa,cutoff):
    s,sv=_window(st,sa,cutoff)
    f,fv=_window(ft,fa,cutoff)
    groups=[{}, {}, {}]
    for w in WINDOWS:
        for dst,values in zip(groups,(_individual(s,sv,w),_individual(f,fv,w),_pair(s,sv,f,fv,w))):
            dst.update({f"w{w}_{k}":v for k,v in values.items()})
    arrays=[np.asarray(list(g.values()),dtype=float) for g in groups]
    if not all(np.isfinite(a).all() for a in arrays):
        raise ValueError("nonfinite external features")
    return *arrays,tuple(tuple(g) for g in groups)


def load_external(root,t,*,offline=False):
    cache=ArchiveCache(Path(root)/"research/480_xgb_v18/archives",offline=offline)
    requests=archive_requests(t)
    st,sa=cache.series("spot",requests)
    ft,fa=cache.series("futures/um",requests)
    out=[[],[],[]]
    keys=None
    for i,cutoff in enumerate(t):
        s,f,c,keys=external_features(st,sa,ft,fa,cutoff)
        for dst,a in zip(out,(s,f,c)):
            dst.append(a)
        if (i+1)%5000==0:
            print(f"V18: aligned {i+1}/{len(t)} markets",file=sys.stderr,flush=True)
    s,f,c=(np.asarray(a) for a in out)
    cov=c[:,keys[2].index("w15_pair_coverage")]
    audit=dict(archives=cache.files,archive_count=len(cache.files),download_bytes=cache.bytes,
        download_requests=cache.requests,spot_minutes=len(st),futures_minutes=len(ft),
        complete_paired_15m=int((cov==1).sum()),mean_paired_15m_coverage=float(cov.mean()),
        empty_paired_15m=int((cov==0).sum()),actual_network_receipt_verified=False,
        completion_margin_seconds=RELEASE//NS)
    return s,f,c,keys,audit


def _variants(x,s,f,c):
    x,s,f,c=(np.asarray(a,dtype=float) for a in (x,s,f,c))
    if any(a.ndim!=2 or len(a)!=len(x) or not np.isfinite(a).all() for a in (x,s,f,c)):
        raise ValueError("invalid paired external data")
    full=np.column_stack((x,s,f,c))
    return dict(snapshot_xgb=x,spot_xgb=np.column_stack((x,s)),
        futures_xgb=np.column_stack((x,f)),full_xgb=full,full_logistic=full)


def _fit(v,y,enc,tune,cal,gate,*,rounds,threads,device):
    from sklearn.linear_model import LogisticRegression
    from threadpoolctl import threadpool_limits
    models,calibrators,thresholds,trials,devices={},{},{},{},{}
    with threadpool_limits(limits=threads):
        for k,a in v.items():
            cols=tuple(range(a.shape[1]))
            if k=="full_logistic":
                m=_Model(cols,.1).fit(a[enc],y[enc],np.ones(len(enc)))
            else:
                m=_Tree(cols,rounds,threads,device).fit(a[enc],y[enc])
                devices[k]=m.actual
            models[k]=m
            trials[k]=float(np.mean((m.predict(a[tune])-y[tune])**2))
            lr=LogisticRegression(max_iter=500).fit(_logit(m.predict(a[cal])).reshape(-1,1),y[cal])
            calibrators[k]=lr
            p=lr.predict_proba(_logit(m.predict(a[gate])).reshape(-1,1))[:,1]
            thresholds[k]=choose_gate(y[gate],p)["threshold"]
        selected=min(trials,key=lambda k:(trials[k],k!="snapshot_xgb",k))
        thresholds["tuned"]=thresholds[selected]
    return models,calibrators,thresholds,selected,trials,devices


def _score(stage,v,idx,threads):
    from threadpoolctl import threadpool_limits
    models,calibrators,_,selected,_,_=stage
    with threadpool_limits(limits=threads):
        p={k:calibrators[k].predict_proba(_logit(m.predict(v[k][idx])).reshape(-1,1))[:,1]
           for k,m in models.items()}
    p["tuned"]=p[selected]
    return p


def benchmark(x,y,s,f,c,*,rounds=160,threads=4,device="cpu"):
    y=np.asarray(y)
    v=_variants(x,s,f,c)
    if y.shape!=(len(x),) or not np.isin(y,[0,1]).all() or min(rounds,threads)<1 or device not in ("cpu","cuda"):
        raise ValueError("invalid V18 benchmark settings")
    pooled={}
    labels=[]
    folds=[]
    for enc,tune,cal,val in research_folds(len(y)):
        ca,g=split_calibration(cal)
        print(f"V18: fold {len(folds)+1}/3",file=sys.stderr,flush=True)
        stage=_fit(v,y,enc,tune,ca,g,rounds=rounds,threads=threads,device=device)
        values=_score(stage,v,val,threads)
        for k,p in values.items():
            pooled.setdefault(k,[]).extend(p)
        labels.extend(y[val])
        folds.append(dict(fit=len(enc),tuning=len(tune),calibration=len(ca),gate=len(g),
            validation=len(val),selected=stage[3],tuning_brier=stage[4],training_devices=stage[5],
            thresholds=stage[2],metrics={k:_metrics(y[val],p) for k,p in values.items()},
            gate_metrics={k:gate_metrics(y[val],p,stage[2][k]) for k,p in values.items()}))
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,
        evaluated_markets=len(labels),folds=folds,
        **_summaries(np.asarray(labels),{k:np.asarray(p) for k,p in pooled.items()},"snapshot_xgb"))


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
    t=np.asarray([r.checkpoint_ts_ns for r in rows],dtype=np.int64)
    s,f,c,keys,audit=load_external(root,t,offline=offline)
    cov=c[:,keys[2].index("w15_pair_coverage")]
    audit["development_complete_fraction"]=float(np.mean(cov[:n]==1))
    audit["reserved_complete_fraction"]=float(np.mean(cov[n:]==1))
    # Never improve apparent accuracy by silently dropping missing markets.
    # Fail closed if the source cannot cover most of either original cohort.
    if min(audit["development_complete_fraction"],audit["reserved_complete_fraction"])<.95:
        print(json.dumps(audit,indent=2),file=sys.stderr)
        raise ValueError("external archive insufficient: requires 95% complete 15m paired coverage in each cohort")
    x=np.asarray([[r.features[k] for k in names] for r in rows])
    y=np.asarray([r.label_yes for r in rows])
    development=benchmark(x[:n],y[:n],s[:n],f[:n],c[:n],rounds=rounds,threads=threads,device=device)
    v=_variants(x,s,f,c)
    w=n//10
    enc=np.arange(n-3*w-4)
    tune=np.arange(n-3*w,n-2*w-4)
    ca,g=split_calibration(np.arange(n-2*w,n))
    print("V18: final refit and incumbent replay",file=sys.stderr,flush=True)
    stage=_fit(v,y,enc,tune,ca,g,rounds=rounds,threads=threads,device=device)
    tail=rows[n:]
    with _holdout_executor() as executor:
        q=np.asarray(_predict_bundle_candidate(bundle,tail,structural_executor=executor,gpu_backends={}))
    values=_score(stage,v,np.arange(n,len(y)),threads)
    values.update(incumbent=q,v5=np.asarray(replay_frozen(frozen,tail)))
    history=dict(**_summaries(y[n:],values,"incumbent"),scored_markets=len(tail),
        frozen_gate={k:gate_metrics(y[n:],values[k],th) for k,th in stage[2].items()},
        live_fusion_replayed=False)
    mask=np.asarray([r.checkpoint_ts_ns>bundle.boundaries.calibration_end_ts_ns for r in tail])
    if mask.any():
        history["after_incumbent_calibration"]=_summaries(y[n:][mask],{k:p[mask] for k,p in values.items()},"incumbent")
    return dict(status="HISTORICAL_RESEARCH_ONLY",promotion_allowed=False,production_changed=False,
        protected_lockbox_used=False,device=device,development_markets=n,archive_audit=audit,
        spot_features=list(keys[0]),futures_features=list(keys[1]),paired_features=list(keys[2]),
        source_scope="BINANCE_SPOT_AND_USDM_BTCUSDT_1M",
        open_interest_liquidations_cross_exchange_implemented=False,
        development=development,final_selected=stage[3],final_tuning_brier=stage[4],
        final_training_devices=stage[5],reserved_history=history,
        saved_live_history=dict(status="NOT_REPLAYED",reason="No verified actual receipt-time futures snapshots"),
        dataset_sha256=frozen.metadata["dataset_sha256"],v5_sha256=frozen.metadata["sha256"],
        incumbent_sha256=bundle.bundle_sha256)


def main():
    from .config import BootstrapSettings
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--rounds",type=int,default=160)
    parser.add_argument("--threads",type=int,default=4)
    parser.add_argument("--device",choices=("cpu","cuda"),default="cpu")
    parser.add_argument("--offline",action="store_true",help="reuse verified cached archives only")
    args=parser.parse_args()
    print(json.dumps(run(args.root,rounds=args.rounds,threads=args.threads,device=args.device,offline=args.offline),
                     indent=2,allow_nan=False))


if __name__=="__main__":
    main()
