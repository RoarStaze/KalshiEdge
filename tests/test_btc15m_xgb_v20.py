import json
import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v20 import (
    NS, STEP, parse_page, page_windows, cross_features, benchmark, PageCache,
)


def test_coinbase_order_and_window_filter():
    start=1782864000
    rows=[[start+300,99,102,100,101,2],[start,98,101,99,100,3],
          [start-300,97,100,98,99,4]]
    t,a=parse_page("coinbase",json.dumps(rows).encode(),start,start+600)
    assert t.tolist()==[(start+300)*NS,(start+600)*NS]
    assert a[0].tolist()==[99.,101.,98.,100.,3.]
    with pytest.raises(ValueError,match="conflicting"):
        parse_page("coinbase",json.dumps(rows+[[start,98,101,99,100,9]]).encode(),start,start+600)


def test_bitstamp_pair_validation():
    start=1782864000
    row=dict(timestamp=str(start),open="100",high="102",low="99",close="101",volume="3")
    raw=json.dumps({"data":{"pair":"BTC/USD","ohlc":[row]}}).encode()
    t,a=parse_page("bitstamp",raw,start,start+300)
    assert t.tolist()==[(start+300)*NS]
    assert a[0,3]==101.
    with pytest.raises(ValueError):
        parse_page("bitstamp",raw.replace(b"BTC/USD",b"ETH/USD"),start,start+300)


def test_windows_cover_lookback_and_no_overlap():
    start=1782864000*NS
    t=np.array([start,start+1000*STEP],dtype=np.int64)
    windows=page_windows(t,288)
    assert windows[0][0]==start//NS-3900
    assert windows[-1][1]>=t[-1]//NS
    assert all(b==c for (_,b),(c,_) in zip(windows,windows[1:]))
    assert all((b-a)//300<=288 for a,b in windows)


def test_cross_reference_is_causal_and_missing_is_masked():
    t=np.arange(1,21,dtype=np.int64)*STEP
    a=np.tile([100.,102.,99.,101.,3.],(20,1))
    b=a.copy()
    b[:,:4]*=1.001
    cutoff=t[16]
    f,names=cross_features((t,a),(t,b),cutoff,100.,100.)
    assert f[names.index("pair_w3_coverage")]==1.
    assert f[names.index("pair_w3_basis_last_bps")]==pytest.approx(np.log(1.001)*10000)
    a[16:,:4]*=9
    g,_=cross_features((t,a),(t,b),cutoff,100.,100.)
    assert np.array_equal(f,g)
    keep=np.arange(len(t))!=14
    g,_=cross_features((t,a),(t[keep],b[keep]),cutoff,100.,100.)
    assert g[names.index("pair_w3_coverage")]==pytest.approx(2/3)
    assert g[names.index("pair_w3_basis_change_bps")]==0.
    assert np.isfinite(g).all()


def test_cache_detects_tampering(tmp_path):
    start=1782864000
    raw=json.dumps([[start,99,102,100,101,2]]).encode()
    cache=PageCache(tmp_path,offline=True)
    cache.store("coinbase",start,start+300,raw)
    t,a=cache.load("coinbase",start,start+300)
    assert len(t)==1 and cache.requests==0
    path=cache.path("coinbase",start,start+300)
    envelope=json.loads(path.read_text())
    envelope["body"]=envelope["body"].replace("101","100")
    path.write_text(json.dumps(envelope))
    with pytest.raises(ValueError,match="digest"):
        cache.load("coinbase",start,start+300)


def test_benchmark_paired():
    rng=np.random.default_rng(20)
    n=600
    x=rng.normal(size=(n,4))
    f=rng.normal(size=(n,3))
    c=rng.normal(size=(n,6))
    y=(x[:,0]+rng.normal(size=n)>0).astype(int)
    result=benchmark(x,y,f,c,rounds=8,threads=1,device="cpu")
    assert result["evaluated_markets"]==180
    assert result["promotion_allowed"] is False
    assert set(result["pooled"])=={"snapshot_xgb","v18_futures_xgb","coinbase_xgb",
        "bitstamp_xgb","cross_xgb","full_xgb","full_logistic","tuned"}
    assert result["matched_coverage"]["full_xgb"]["0.40"]["selected"]==72
