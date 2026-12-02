"""V20: independent USD spot price discovery and settlement-reference proxies."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys
import threading
import time
from urllib.error import HTTPError,URLError
from urllib.parse import urlencode
from urllib.request import Request,urlopen

import numpy as np

from .platonic import _metrics,research_folds
from .xgb_v4 import split_calibration,gate_metrics
from .xgb_v5 import FILENAME,load_frozen
from .xgb_v5_historical import replay_frozen
from .xgb_v8 import _summaries
from .xgb_v12 import load_rows
from .xgb_v18 import load_external,_fit,_score

NS=1_000_000_000
STEP=300*NS
WINDOWS=(1,3,6,12)
MAX_REQUESTS=600
MAX_BYTES=96*1024*1024
MAX_PAGE=256*1024
RELEASE=NS
LIMITS={"coinbase":288,"bitstamp":960}


def page_windows(t,limit):
    t=np.asarray(t)
    if (t.ndim!=1 or not len(t) or not np.issubdtype(t.dtype,np.integer)
        or np.any(np.diff(t)<=0) or not 1<=limit<=960):
        raise ValueError("invalid chronological page request")
    first=int(t[0]//STEP)*300-3900
    last=(int(t[-1]//STEP)+1)*300
    if last-first>730*86400:
        raise ValueError("request exceeds two-year history bound")
    return [(a,min(a+limit*300,last)) for a in range(first,last,limit*300)]


def parse_page(venue,raw,start,end):
    if venue not in LIMITS or start%300 or end%300 or not start<end or len(raw)>MAX_PAGE:
        raise ValueError("invalid response bounds")
    obj=json.loads(raw)
    if venue=="coinbase":
        if not isinstance(obj,list):
            raise ValueError("unexpected Coinbase candle response")
        rows=obj
    else:
        if not isinstance(obj,dict) or not isinstance(obj.get("data"),dict):
            raise ValueError("unexpected Bitstamp candle response")
        data=obj["data"]
        pair=data.get("pair",data.get("market"))
        if pair not in ("BTC/USD","BTCUSD","btcusd") or not isinstance(data.get("ohlc"),list):
            raise ValueError("Bitstamp pair/schema mismatch")
        rows=data["ohlc"]
    seen={}
    for row in rows:
        if venue=="coinbase":
            if not isinstance(row,list) or len(row)!=6:
                raise ValueError("invalid Coinbase candle row")
            raw_t,lo,hi,o,c,vol=row
        else:
            raw_t,o,hi,lo,c,vol=(row[k] for k in ("timestamp","open","high","low","close","volume"))
        ts=int(raw_t)
        if float(raw_t)!=ts or ts%300:
            raise ValueError("invalid candle timestamp grid")
        # Coinbase documents that responses may include earlier buckets;
        # never let them escape their requested half-open interval.
        if not start<=ts<end:
            continue
        a=tuple(map(float,(o,hi,lo,c,vol)))
        o,h,l,c,v=a
        if not np.isfinite(a).all() or min(o,h,l,c)<=0 or h<max(o,l,c) or l>min(o,h,c) or v<0:
            raise ValueError("invalid OHLCV")
        if ts in seen and seen[ts]!=a:
            raise ValueError("conflicting duplicate candle")
        seen[ts]=a
    keys=sorted(seen)
    return np.asarray([(k+300)*NS for k in keys],dtype=np.int64),np.asarray([seen[k] for k in keys],dtype=float).reshape(-1,5)


def _url(venue,start,end):
    if venue=="coinbase":
        iso=lambda ts:datetime.fromtimestamp(ts,timezone.utc).isoformat()
        return "https://api.exchange.coinbase.com/products/BTC-USD/candles?"+urlencode(
            dict(granularity=300,start=iso(start),end=iso(end)))
    if venue=="bitstamp":
        # Bitstamp gives precedence to end if both bounds are sent.
        # Request one extra candle and filter strictly to the requested range.
        return "https://www.bitstamp.net/api/v2/ohlc/btcusd/?"+urlencode(
            dict(step=300,end=end-1,limit=(end-start)//300+1,exclude_current_candle="true"))
    raise ValueError("unsupported venue")


class PageCache:
    def __init__(self,root,*,offline=False):
        self.root=Path(root)
        self.offline=offline
        self.requests=0
        self.bytes=0
        self.reserved=0
        self.last=0.
        self.lock=threading.Lock()
        self.pages={}
    def path(self,venue,start,end):
        if venue not in LIMITS:
            raise ValueError("unknown venue")
        return self.root/venue/f"{start}-{end}.json"
    def store(self,venue,start,end,raw):
        parse_page(venue,raw,start,end)
        dest=self.path(venue,start,end)
        dest.parent.mkdir(parents=True,exist_ok=True)
        payload=dict(venue=venue,start=start,end=end,url=_url(venue,start,end),
            sha256=hashlib.sha256(raw).hexdigest(),body=raw.decode("utf-8"))
        temp=dest.with_suffix(".part")
        temp.write_text(json.dumps(payload,separators=(",",":")),encoding="utf-8")
        temp.replace(dest)
    def fetch(self,url):
        if self.offline:
            raise FileNotFoundError("offline cache miss: "+url)
        for attempt in range(3):
            with self.lock:
                if self.requests>=MAX_REQUESTS or self.bytes+self.reserved+MAX_PAGE>MAX_BYTES:
                    raise ValueError("V20 download budget exceeded")
                self.requests+=1
                self.reserved+=MAX_PAGE
                delay=max(0.,self.last+.5-time.monotonic())
                if delay:
                    time.sleep(delay)
                self.last=time.monotonic()
            raw=b""
            retry=None
            try:
                with urlopen(Request(url,headers={"User-Agent":"KalshiEdge-research/20",
                    "Accept":"application/json"}),timeout=20) as response:
                    raw=response.read(MAX_PAGE+1)
                if len(raw)>MAX_PAGE:
                    raise ValueError("response exceeds page byte limit")
                return raw
            except HTTPError as exc:
                if exc.code not in (429,500,502,503,504) or attempt==2:
                    raise
                hint=exc.headers.get("Retry-After")
                retry=2**(attempt+1)
                if hint is not None:
                    try:
                        retry=max(retry,float(hint))
                    except ValueError:
                        raise ValueError("non-numeric Retry-After; stop rather than ignore server") from exc
                    if not np.isfinite(retry) or retry>30:
                        raise ValueError("server retry delay exceeds bounded research budget") from exc
            except (URLError,TimeoutError):
                if attempt==2:
                    raise
                retry=2**(attempt+1)
            finally:
                with self.lock:
                    self.bytes+=len(raw)
                    self.reserved-=MAX_PAGE
            time.sleep(retry)
        raise RuntimeError("unreachable retry loop")
    def load(self,venue,start,end):
        path=self.path(venue,start,end)
        url=_url(venue,start,end)
        if path.exists():
            if path.stat().st_size>2*MAX_PAGE+4096:
                raise ValueError("oversized cached response")
            obj=json.loads(path.read_text(encoding="utf-8"))
            if (obj.get("venue"),obj.get("start"),obj.get("end"),obj.get("url"))!=(venue,start,end,url):
                raise ValueError("cached request identity mismatch")
            raw=obj["body"].encode("utf-8")
            if hashlib.sha256(raw).hexdigest()!=obj.get("sha256"):
                raise ValueError("cached response digest mismatch")
        else:
            raw=self.fetch(url)
            self.store(venue,start,end,raw)
        t,a=parse_page(venue,raw,start,end)
        with self.lock:
            self.pages[f"{venue}/{start}-{end}"]=dict(sha256=hashlib.sha256(raw).hexdigest(),rows=len(t))
        return t,a
    def series(self,venue,t):
        pages=page_windows(t,LIMITS[venue])
        def load(bounds):
            return self.load(venue,*bounds)
        parts=[]
        with ThreadPoolExecutor(max_workers=4) as pool:
            for i,p in enumerate(pool.map(load,pages),1):
                parts.append(p)
                if i%25==0 or i==len(pages):
                    print(f"V20: {venue} {i}/{len(pages)} pages",file=sys.stderr,flush=True)
        stamps=np.concatenate([p[0] for p in parts])
        values=np.concatenate([p[1] for p in parts])
        if not len(stamps) or np.any(np.diff(stamps)<=0):
            raise ValueError("empty or overlapping USD venue series")
        return stamps,values


def _window(series,cutoff):
    t,a=series
    last=((int(cutoff)-RELEASE)//STEP)*STEP
    grid=last-np.arange(11,-1,-1,dtype=np.int64)*STEP
    values=np.zeros((12,5))
    valid=np.zeros(12,dtype=bool)
    if len(t):
        pos=np.searchsorted(t,grid)
        safe=np.minimum(pos,len(t)-1)
        valid=(pos<len(t))&(t[safe]==grid)
        values[valid]=a[safe[valid]]
    return values,valid


def _corr(a,b):
    if len(a)<3 or np.std(a)<1e-10 or np.std(b)<1e-10:
        return 0.
    return float(np.corrcoef(a,b)[0,1])


def cross_features(coinbase,bitstamp,cutoff,strike,binance_price):
    if not np.isfinite([strike,binance_price]).all() or min(strike,binance_price)<=0:
        raise ValueError("invalid strike or BTC reference")
    a,av=_window(coinbase,cutoff)
    b,bv=_window(bitstamp,cutoff)
    d={}
    for venue,values,valid in (("coinbase",a,av),("bitstamp",b,bv)):
        d[venue+"_strike_distance_bps"]=float(np.log(values[-1,3]/strike)*10000) if valid[-1] else 0.
        d[venue+"_snapshot_binance_gap_bps"]=float(np.log(values[-1,3]/binance_price)*10000) if valid[-1] else 0.
        # Opening 5-minute candle ending at the market opening time can be
        # used at the later 480s checkpoint. It is not the 60s BRTI average.
        opening,ov=_window((coinbase if venue=="coinbase" else bitstamp),int(cutoff)-420*NS+RELEASE)
        d[venue+"_open_available"]=float(ov[-1])
        d[venue+"_open_strike_gap_bps"]=float(np.log(opening[-1,3]/strike)*10000) if ov[-1] else 0.
        for w in WINDOWS:
            x,v=values[-w:],valid[-w:]
            observed=x[v]
            fields=dict(coverage=float(v.mean()),last_available=float(v[-1]),
                return_bps=float(np.log(x[-1,3]/x[0,0])*10000) if v.all() else 0.,
                range_bps=float(np.log(observed[:,1].max()/observed[:,2].min())*10000) if len(observed) else 0.,
                intrabar_rv_bps=float(np.sqrt(np.sum(np.log(observed[:,3]/observed[:,0])**2))*10000) if len(observed) else 0.,
                volume_log=float(np.log1p(observed[:,4].sum())))
            d.update({f"{venue}_w{w}_{k}":v for k,v in fields.items()})
    for w in WINDOWS:
        x,v,y,u=a[-w:],av[-w:],b[-w:],bv[-w:]
        pair=v&u
        basis=np.log(y[pair,3]/x[pair,3])*10000
        xx,yy=x[pair],y[pair]
        last=bool(pair[-1])
        equal=(x[-1,3]+y[-1,3])*.5 if last else 0.
        volume=x[-1,4]+y[-1,4]
        weighted=(x[-1,3]*x[-1,4]+y[-1,3]*y[-1,4])/volume if last and volume>0 else equal
        r1=np.log(xx[:,3]/xx[:,0])
        r2=np.log(yy[:,3]/yy[:,0])
        adj=pair[:-1]&pair[1:]
        safe_x=np.where(v,x[:,0],1.)
        safe_y=np.where(u,y[:,0],1.)
        rx=np.log(np.where(v,x[:,3],1.)/safe_x)
        ry=np.log(np.where(u,y[:,3],1.)/safe_y)
        fields=dict(coverage=float(pair.mean()),last_available=float(last),
            basis_last_bps=float(np.log(y[-1,3]/x[-1,3])*10000) if last else 0.,
            basis_mean_bps=float(basis.mean()) if len(basis) else 0.,
            basis_std_bps=float(basis.std()) if len(basis) else 0.,
            basis_change_bps=float(basis[-1]-basis[0]) if pair.all() else 0.,
            equal_strike_bps=float(np.log(equal/strike)*10000) if last else 0.,
            weighted_strike_bps=float(np.log(weighted/strike)*10000) if last else 0.,
            equal_snapshot_binance_gap_bps=float(np.log(equal/binance_price)*10000) if last else 0.,
            return_correlation=_corr(r1,r2),
            coinbase_leads_corr=_corr(rx[:-1][adj],ry[1:][adj]),
            bitstamp_leads_corr=_corr(ry[:-1][adj],rx[1:][adj]),
            volume_ratio_log=float(np.log((1+yy[:,4].sum())/(1+xx[:,4].sum()))))
        d.update({f"pair_w{w}_{k}":v for k,v in fields.items()})
    result=np.asarray(list(d.values()),dtype=float)
    if not np.isfinite(result).all():
        raise ValueError("nonfinite cross-exchange features")
    return result,tuple(d)


def load_cross(root,rows,*,offline):
    cache=PageCache(Path(root)/"research/480_xgb_v20/pages",offline=offline)
    t=np.asarray([r.checkpoint_ts_ns for r in rows],dtype=np.int64)
    cb=cache.series("coinbase",t)
    bs=cache.series("bitstamp",t)
    vectors=[]
    for i,row in enumerate(rows,1):
        a,names=cross_features(cb,bs,row.checkpoint_ts_ns,row.features["strike"],row.features["btc_close"])
        vectors.append(a)
        if i%5000==0:
            print(f"V20: aligned {i}/{len(rows)} markets",file=sys.stderr,flush=True)
    return np.asarray(vectors),names,dict(pages=cache.pages,page_count=len(cache.pages),
        downloaded_bytes=cache.bytes,download_requests=cache.requests,
        coinbase_bars=len(cb[0]),bitstamp_bars=len(bs[0]),bar_seconds=300,
        response_hashes_are_local_not_exchange_signed=True,actual_network_receipt_verified=False)


def _variants(x,f,c,groups=None):
    x,f,c=(np.asarray(a,dtype=float) for a in (x,f,c))
    if any(a.ndim!=2 or len(a)!=len(x) or not np.isfinite(a).all() for a in (x,f,c)):
        raise ValueError("invalid V20 matrices")
    if groups is None:
        groups=np.array_split(np.arange(c.shape[1]),3)
    cb,bs,pair=groups
    if sorted([int(i) for g in groups for i in g])!=list(range(c.shape[1])) or any(not len(g) for g in groups):
        raise ValueError("invalid source feature groups")
    full=np.column_stack((x,f,c))
    return dict(snapshot_xgb=x,v18_futures_xgb=np.column_stack((x,f)),
        coinbase_xgb=np.column_stack((x,c[:,cb])),bitstamp_xgb=np.column_stack((x,c[:,bs])),
        cross_xgb=np.column_stack((x,c)),full_xgb=full,full_logistic=full)


def benchmark(x,y,f,c,*,groups=None,rounds=160,threads=4,device="cpu"):
    y=np.asarray(y)
    v=_variants(x,f,c,groups)
    if y.shape!=(len(x),) or not np.isin(y,[0,1]).all() or min(rounds,threads)<1 or device not in ("cpu","cuda"):
        raise ValueError("invalid V20 research settings")
    pooled={}
    labels=[]
    folds=[]
    for enc,tune,cal,val in research_folds(len(y)):
        ca,g=split_calibration(cal)
        print(f"V20: fold {len(folds)+1}/3",file=sys.stderr,flush=True)
        stage=_fit(v,y,enc,tune,ca,g,rounds=rounds,threads=threads,device=device)
        values=_score(stage,v,val,threads)
        for k,p in values.items():
            pooled.setdefault(k,[]).extend(p)
        labels.extend(y[val])
        folds.append(dict(validation=len(val),selected=stage[3],tuning_brier=stage[4],
            training_devices=stage[5],thresholds=stage[2],
            metrics={k:_metrics(y[val],p) for k,p in values.items()},
            gate_metrics={k:gate_metrics(y[val],p,stage[2][k]) for k,p in values.items()}))
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,
        evaluated_markets=len(labels),folds=folds,
        **_summaries(np.asarray(labels),{k:np.asarray(p) for k,p in pooled.items()},"v18_futures_xgb"))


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
    # Download/validate new source first, before expensive V18 extraction.
    c,cnames,audit=load_cross(root,rows,offline=offline)
    complete=c[:,cnames.index("pair_w3_coverage")]==1
    audit["development_complete_15m"]=float(complete[:n].mean())
    audit["reserved_complete_15m"]=float(complete[n:].mean())
    print("V20 coverage: "+json.dumps({k:v for k,v in audit.items() if k!="pages"}),file=sys.stderr,flush=True)
    if min(audit["development_complete_15m"],audit["reserved_complete_15m"])<.95:
        raise ValueError("less than 95% complete paired USD 15-minute coverage; no benchmark")
    anchor={}
    for venue in ("coinbase","bitstamp"):
        valid=c[:,cnames.index(venue+"_open_available")]>0
        gap=c[:,cnames.index(venue+"_open_strike_gap_bps")]
        anchor[venue]=dict(available=int(valid.sum()),mean_abs_bps=float(np.abs(gap[valid]).mean()) if valid.any() else None)
    both=(c[:,cnames.index("coinbase_open_available")]>0)&(c[:,cnames.index("bitstamp_open_available")]>0)
    if both.any():
        a=c[both,cnames.index("coinbase_open_strike_gap_bps")]
        b=c[both,cnames.index("bitstamp_open_strike_gap_bps")]
        equal=10000*np.log((np.exp(a/10000)+np.exp(b/10000))*.5)
        anchor["paired"]=dict(available=int(both.sum()),coinbase_mae_bps=float(np.abs(a).mean()),
            bitstamp_mae_bps=float(np.abs(b).mean()),equal_mae_bps=float(np.abs(equal).mean()))
    _,f,_,_,v18audit=load_external(root,t,offline=True)
    x=np.asarray([[r.features[k] for k in names] for r in rows])
    y=np.asarray([r.label_yes for r in rows])
    groups=tuple(np.asarray([i for i,k in enumerate(cnames) if k.startswith(prefix+"_")],dtype=int)
                 for prefix in ("coinbase","bitstamp","pair"))
    development=benchmark(x[:n],y[:n],f[:n],c[:n],groups=groups,rounds=rounds,threads=threads,device=device)
    v=_variants(x,f,c,groups)
    w=n//10
    enc=np.arange(n-3*w-4)
    tune=np.arange(n-3*w,n-2*w-4)
    ca,g=split_calibration(np.arange(n-2*w,n))
    print("V20: final refit and incumbent replay",file=sys.stderr,flush=True)
    stage=_fit(v,y,enc,tune,ca,g,rounds=rounds,threads=threads,device=device)
    tail=rows[n:]
    with _holdout_executor() as executor:
        q=np.asarray(_predict_bundle_candidate(bundle,tail,structural_executor=executor,gpu_backends={}))
    values=_score(stage,v,np.arange(n,len(y)),threads)
    values.update(incumbent=q,v5=np.asarray(replay_frozen(frozen,tail)))
    history=dict(**_summaries(y[n:],values,"incumbent"),scored_markets=len(tail),
        frozen_gate={k:gate_metrics(y[n:],values[k],th) for k,th in stage[2].items()},live_fusion_replayed=False)
    mask=np.asarray([r.checkpoint_ts_ns>bundle.boundaries.calibration_end_ts_ns for r in tail])
    if mask.any():
        history["after_incumbent_calibration"]=_summaries(y[n:][mask],{k:a[mask] for k,a in values.items()},"incumbent")
    return dict(status="HISTORICAL_RESEARCH_ONLY",promotion_allowed=False,production_changed=False,
        protected_lockbox_used=False,device=device,development_markets=n,archive_audit=audit,
        cross_feature_names=list(cnames),feature_count=len(cnames),opening_strike_proxy_diagnostic=anchor,
        actual_brti_reconstruction=False,kraken_implemented=False,adaptive_weights_implemented=False,
        v18_archive_audit=v18audit,development=development,final_selected=stage[3],
        final_tuning_brier=stage[4],final_training_devices=stage[5],reserved_history=history,
        saved_live_history=dict(status="NOT_REPLAYED",reason="No verified USD venue receipt-time snapshots"),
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
