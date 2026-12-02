import hashlib
import io
import zipfile
from datetime import date
import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v18 import (
    NS, MINUTE, parse_archive, verify_checksum, external_features, benchmark,
    archive_requests,
)

def payload(unit):
    start=1767225600*unit
    rows=["open_time,open,high,low,close,volume,close_time,quote_volume,count,taker_buy_volume,taker_buy_quote_volume,ignore"]
    for i in range(3):
        ts=start+i*60*unit
        rows.append(f"{ts},100,102,99,101,10,{ts+60*unit-1},1010,20,6,606,0")
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("BTCUSDT-1m-2026-01-01.csv","\n".join(rows))
    return buf.getvalue()

def test_archive_units_and_checksum():
    name="BTCUSDT-1m-2026-01-01.zip"
    a=payload(1000)
    check=(hashlib.sha256(a).hexdigest()+"  "+name+"\n").encode()
    assert verify_checksum(a,check,name)==hashlib.sha256(a).hexdigest()
    with pytest.raises(ValueError):
        verify_checksum(a+b"changed",check,name)
    with pytest.raises(ValueError):
        verify_checksum(a,check,"wrong.zip")
    t,x=parse_archive(a,name,date(2026,1,1),date(2026,1,2))
    u,y=parse_archive(payload(1000000),name,date(2026,1,1),date(2026,1,2))
    assert np.array_equal(t,u)
    assert np.array_equal(x,y)
    assert t[0]==1767225660*NS
    assert x[0,3]==101
    with pytest.raises(ValueError):
        parse_archive(a,name,date(2026,1,2),date(2026,1,3))

def bars(n=90):
    t=np.arange(1,n+1,dtype=np.int64)*MINUTE
    p=100+np.arange(n)*.01
    s=np.column_stack((p,p+.1,p-.1,p+.02,np.ones(n)*10,np.ones(n)*20,np.ones(n)*6))
    f=s.copy()
    f[:,:4]*=1.001
    return t,s,f

def test_external_alignment_and_no_future_candle():
    t,s,f=bars()
    cutoff=t[70]+NS
    a,b,c,keys=external_features(t,s,t,f,cutoff)
    assert a[keys[0].index("w15_coverage")]==1.
    assert c[keys[2].index("w15_basis_last_bps")]==pytest.approx(np.log(1.001)*10000)
    f[71:,:4]*=2
    aa,bb,cc,_=external_features(t,s,t,f,cutoff)
    assert np.array_equal(a,aa) and np.array_equal(b,bb) and np.array_equal(c,cc)
    # Exact cutoff bar is excluded by the one-second release margin.
    _,_,d,k=external_features(t,s,t,f,t[71])
    assert d[k[2].index("w15_basis_last_bps")]==pytest.approx(np.log(1.001)*10000)

def test_missing_minute_not_filled():
    t,s,f=bars()
    keep=np.arange(len(t))!=65
    _,b,c,keys=external_features(t,s,t[keep],f[keep],t[70]+NS)
    assert b[keys[1].index("w15_coverage")]==pytest.approx(14/15)
    assert c[keys[2].index("w15_pair_coverage")]==pytest.approx(14/15)
    assert c[keys[2].index("w15_basis_change_bps")]==0.
    assert np.isfinite(c).all()

def test_month_requests_include_lookback_and_last_day():
    first=int(1767225600*NS)
    result=archive_requests(np.array([first,first+120*MINUTE],dtype=np.int64))
    assert [x[0] for x in result]==["2025-12","2026-01"]
    assert result[0][1]==[date(2025,12,31)]
    assert result[1][1]==[date(2026,1,1)]

def test_walk_forward_same_markets():
    rng=np.random.default_rng(18)
    n=600
    z=rng.normal(size=n)
    x=np.column_stack((z,rng.normal(size=n)))
    s=rng.normal(size=(n,4))
    f=np.column_stack((z+rng.normal(size=n),rng.normal(size=n)))
    c=rng.normal(size=(n,3))
    y=(z+rng.normal(size=n)>0).astype(int)
    result=benchmark(x,y,s,f,c,rounds=8,threads=1,device="cpu")
    assert result["evaluated_markets"]==180
    assert not result["promotion_allowed"]
    assert set(result["pooled"])=={"snapshot_xgb","spot_xgb","futures_xgb","full_xgb","full_logistic","tuned"}
    assert result["matched_coverage"]["full_xgb"]["0.40"]["selected"]==72


def test_offline_cache_integrity(tmp_path):
    from kalshi_edge.bootstrap.xgb_v18 import ArchiveCache
    name="BTCUSDT-1m-2026-01-01.zip"
    raw=payload(1000)
    p=tmp_path/"spot"/"daily"/"klines"/"BTCUSDT"/"1m"/name
    p.parent.mkdir(parents=True)
    p.write_bytes(raw)
    p.with_name(name+".CHECKSUM").write_text(hashlib.sha256(raw).hexdigest()+"  "+name+"\n")
    cache=ArchiveCache(tmp_path,offline=True)
    t,a=cache.load("spot","daily","2026-01-01",date(2026,1,1),date(2026,1,2))
    assert len(t)==3 and cache.requests==0
    p.write_bytes(raw+b"invalid")
    with pytest.raises(ValueError,match="SHA256"):
        cache.load("spot","daily","2026-01-01",date(2026,1,1),date(2026,1,2))
    with pytest.raises(FileNotFoundError):
        cache.load("futures/um","daily","2026-01-01",date(2026,1,1),date(2026,1,2))
