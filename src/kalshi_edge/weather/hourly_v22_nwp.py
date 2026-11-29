"""V22: archived HRRR/NBM temperature tendencies; retrospective research only."""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import sys
from collections import Counter
from datetime import timedelta
from pathlib import Path

from .nwp_collection import nwp_url, fetch_grib_temperature, decode_station_temperatures

MODELS=("HRRR","NBM")
ASSUMED_DELAY=timedelta(hours=2)


def cycle_plan(target,anchor,asof):
    # A fixed target-relative cycle permits reuse across cities and horizons.
    # No forecast field is admitted before the conservative assumed delay.
    if (target.minute or target.second or target.microsecond or
            not anchor<=asof<target or not timedelta(0)<target-anchor<=timedelta(hours=2)):
        return None
    run=target-timedelta(hours=3)
    if run+ASSUMED_DELAY>asof:
        return None
    lo=anchor.replace(minute=0,second=0,microsecond=0)
    hi=lo if anchor==lo else lo+timedelta(hours=1)
    if lo<=run:
        return None
    return run,tuple(sorted({lo,hi,target}))


def nwp_delta(read,model,target,anchor,asof,weights):
    if model not in MODELS:
        raise ValueError("INVALID_NWP_MODEL")
    plan=cycle_plan(target,anchor,asof)
    if plan is None:
        return None
    run,valid=plan
    if not weights or any(type(w) not in (float,int) or not math.isfinite(w) or w<=0
                          for w in weights.values()) or abs(sum(weights.values())-1.)>1e-5:
        raise ValueError("INVALID_NWP_WEIGHTS")
    fields={}
    for at in valid:
        field=read(model,run,at)
        if field is None:
            return None
        if any(s not in field or type(field[s]) not in (int,float)
               or not math.isfinite(field[s]) or not 150<field[s]<350 for s in weights):
            return None
        fields[at]=field
    lo=anchor.replace(minute=0,second=0,microsecond=0)
    hi=lo if anchor==lo else lo+timedelta(hours=1)
    alpha=(anchor-lo).total_seconds()/3600.
    delta=1.8*sum(w*(fields[target][s]-
        ((1-alpha)*fields[lo][s]+alpha*fields[hi][s])) for s,w in weights.items())
    return max(-10.,min(10.,delta))


def family_delta(pred,family):
    fields=pred.get("v22_deltas",{})
    models=MODELS if family=="BOTH" else (family,)
    vals=[fields.get(m) for m in models]
    if any(type(v) not in (int,float) or not math.isfinite(v) or abs(v)>10 for v in vals):
        return None
    return sum(vals)/len(vals)


def forecast_nwp(row,pred,base,fit):
    w=fit["weight"]
    if type(w) not in (float,int) or not math.isfinite(w) or not 0<=w<=1:
        raise ValueError("INVALID_NWP_BLEND")
    if w==0:
        return dict(base)
    delta=family_delta(pred,fit["family"])
    if delta is None:
        return dict(base)
    mu=max(-129.,min(159.,row["current"]+delta))
    sigma=row["sigma"]
    p=.5*math.erfc((row["strike"]-mu)/(math.sqrt(2)*sigma))
    old=base["mean"]
    variance=(1-w)*base["sigma"]**2+w*sigma**2+w*(1-w)*(old-mu)**2
    return dict(base,mean=(1-w)*old+w*mu,sigma=math.sqrt(variance),
                p=(1-w)*base["p"]+w*p)


def fit_nwp(rows):
    # All candidates evaluated on the same training rows, with fallback.
    default={"family":"NONE","weight":0.}
    if not rows:
        return default
    def loss(fit):
        return sum((forecast_nwp(r,p,b,fit)["p"]-r["outcome"])**2
                   for r,p,b in rows)/len(rows)+.002*fit["weight"]**2
    candidates=[default]
    for family in ("HRRR","NBM","BOTH"):
        if sum(family_delta(p,family) is not None for _,p,_ in rows)>=48:
            candidates.extend({"family":family,"weight":w} for w in (.1,.25,.5,.75,1.))
    return min(candidates,key=lambda f:(loss(f),f["weight"]))


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False)


class _SyncAdapter:
    """Reuse the audited async range reader with the replay's sync client."""
    def __init__(self,client):
        self.client=client
    async def get(self,*a,**kw):
        return self.client.get(*a,**kw)
    async def head(self,*a,**kw):
        return self.client.head(*a,**kw)


class FieldArchive:
    """Cache station samples only, not CONUS grids. Failed fields stay missing."""
    def __init__(self,client,cache,coords,limit=0):
        self.client=client
        self.cache=Path(cache)
        self.cache.mkdir(parents=True,exist_ok=True)
        self.coords={s:list(v) for s,v in sorted(coords.items())}
        self.limit=limit
        self.memo={}
        self.stats=Counter()
        self.errors=Counter()
        self.error_examples=[]
        self.sources=[]
        self.disabled=False

    def read(self,model,run,valid):
        key=(model,run,valid)
        if key in self.memo:
            return self.memo[key]
        if self.disabled or not self.coords:
            return None
        hours=(valid-run).total_seconds()/3600.
        if not hours.is_integer() or not 1<=hours<=48:
            raise ValueError("INVALID_ARCHIVE_LEAD")
        url=nwp_url(model,run,int(hours))
        identity=dict(schema="V22_NWP_SAMPLES_V1",url=url,run=run.isoformat(),
                      valid=valid.isoformat(),coordinates=self.coords)
        file=self.cache/(hashlib.sha256(canonical(identity).encode()).hexdigest()+".json")
        try:
            if file.is_file():
                if file.stat().st_size>100000:
                    raise ValueError("OVERSIZED_NWP_CACHE")
                record=json.loads(file.read_text(encoding="utf-8"))
                digest=record.pop("sample_record_sha256")
                if record["identity"]!=identity or hashlib.sha256(canonical(record).encode()).hexdigest()!=digest:
                    raise ValueError("INVALID_NWP_CACHE")
                self.stats["cache_hits"]+=1
            else:
                if self.limit and self.stats["download_attempts"]>=self.limit:
                    self.stats["budget_skips"]+=1
                    self.memo[key]=None
                    return None
                self.stats["download_attempts"]+=1
                # Stop repeated network calls if the decoder is missing.
                import importlib.util
                if any(importlib.util.find_spec(m) is None for m in ("numpy","xarray","cfgrib","eccodes")):
                    self.disabled=True
                    raise ImportError("NOAA_GRIB_DECODER_UNAVAILABLE")
                if self.stats["download_attempts"]%25==1:
                    print(f"V22 NWP fields: {self.stats['download_attempts']} attempts, "
                          f"{self.stats['downloaded']} downloaded, {self.stats['cache_hits']} cache hits",
                          file=sys.stderr,flush=True)
                raw=asyncio.run(fetch_grib_temperature(_SyncAdapter(self.client),url))
                samples=decode_station_temperatures(raw,self.coords,expected_run=run,expected_valid_at=valid)
                record=dict(identity=identity,field_sha256=hashlib.sha256(raw).hexdigest(),
                            kelvin=samples)
                digest=hashlib.sha256(canonical(record).encode()).hexdigest()
                tmp=file.with_suffix(".tmp")
                tmp.write_text(canonical(dict(record,sample_record_sha256=digest)),encoding="utf-8")
                os.replace(tmp,file)
                self.stats["downloaded"]+=1
            values=record["kelvin"]
            field_digest=record["field_sha256"]
            if (not isinstance(field_digest,str) or len(field_digest)!=64 or
                any(c not in "0123456789abcdef" for c in field_digest) or
                set(values)!=set(self.coords) or any(type(v) not in (float,int) or
                not math.isfinite(v) or not 150<v<350 for v in values.values())):
                raise ValueError("INVALID_NWP_SAMPLES")
            self.sources.append(dict(url=url,run=run.isoformat(),valid=valid.isoformat(),
                                     field_sha256=field_digest,sample_record_sha256=digest))
            self.memo[key]=values
        except Exception as exc:
            self.stats["failed_fields"]+=1
            self.errors[type(exc).__name__]+=1
            if len(self.error_examples)<20:
                self.error_examples.append(dict(url=url,error=f"{type(exc).__name__}: {exc}"[:240]))
            self.memo[key]=None
        return self.memo[key]
