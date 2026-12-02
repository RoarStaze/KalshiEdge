from datetime import date
import io
import zipfile

import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v19 import (
    NS, MINUTE, METRIC_COLUMNS, parse_metrics, merge_metrics, positioning_features,
    parse_reference, parse_funding, reference_features, funding_features, benchmark,
)


def zipped(name,body):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(name,body)
    return buf.getvalue()


def test_metrics_header_and_missing_values():
    name="BTCUSDT-metrics-2026-07-01.zip"
    head="create_time,symbol,"+",".join(METRIC_COLUMNS)
    raw=zipped(name[:-4]+".csv",head+"\n2026-07-01 00:00:00,BTCUSDT,100,10000,1,2,3,\n")
    t,a=parse_metrics(raw,name,date(2026,7,1))
    assert t[0]==1782864000*NS
    assert np.isnan(a[0,-1])
    with pytest.raises(ValueError):
        parse_metrics(raw,name,date(2026,7,2))


def test_conflicting_midnight_records_are_removed_not_overwritten():
    t,a,info=merge_metrics([(np.array([1,2]),np.array([[1.,2.],[3.,4.]])),
                           (np.array([2,3]),np.array([[9.,4.],[5.,6.]]))])
    assert t.tolist()==[1,3]
    assert info["conflicting_timestamps"]==1


def test_positioning_lag_and_future_invariance():
    t=np.arange(20,dtype=np.int64)*5*MINUTE
    a=np.tile(np.array([100.,10000.,1.,2.,3.,1.]),(20,1))
    a[:,0]=np.arange(100,120)
    cutoff=t[12]+6*MINUTE
    p,n=positioning_features(t,a,cutoff,lag_minutes=6)
    assert p[n.index("oi_log_level")]==pytest.approx(np.log(112.))
    a[13:,:]=9999.
    q,_=positioning_features(t,a,cutoff,lag_minutes=6)
    assert np.array_equal(p,q)
    q,_=positioning_features(t,a,cutoff,lag_minutes=11)
    assert q[n.index("oi_log_level")]==pytest.approx(np.log(111.))


def test_signed_premium_and_funding_archive():
    start=1782864000000
    name="BTCUSDT-1m-2026-07.zip"
    raw=zipped(name[:-4]+".csv",f"{start},-0.001,0.001,-0.002,-0.0005,0,{start+59999},0,0,0,0,0\n")
    t,a=parse_reference(raw,name,date(2026,7,1),date(2026,8,1),signed=True)
    assert t[0]==(start+60000)*1000000
    assert a[0,-1]==-.0005
    with pytest.raises(ValueError):
        parse_reference(raw,name,date(2026,7,1),date(2026,8,1),signed=False)
    name="BTCUSDT-fundingRate-2026-07.zip"
    raw=zipped(name[:-4]+".csv",f"calc_time,funding_interval_hours,last_funding_rate\n{start},8,-0.0001\n")
    u,b=parse_funding(raw,name,date(2026,7,1),date(2026,8,1))
    assert b[0,1]==-.0001
    f,k=funding_features(u,b,u[0]+MINUTE-1)
    assert f[k.index("funding_available")]==0
    f,k=funding_features(u,b,u[0]+MINUTE)
    assert f[k.index("funding_rate_bps")]==-1.


def test_reference_completion_margin():
    t=np.arange(1,61,dtype=np.int64)*MINUTE
    m=np.tile([101.,102.,100.,101.],(60,1))
    i=np.tile([100.,101.,99.,100.],(60,1))
    p=np.tile([-.001,.001,-.002,-.0005],(60,1))
    a,n=reference_features((t,m),(t,i),(t,p),t[-1])
    assert a[n.index("w15_mark_index_last_bps")]==pytest.approx(np.log(1.01)*10000)
    assert a[n.index("w15_premium_last_bps")]==-5.
    m[-1,:]=1000.
    b,_=reference_features((t,m),(t,i),(t,p),t[-1])
    assert np.array_equal(a,b)


def test_paired_walk_forward():
    rng=np.random.default_rng(19)
    n=600
    x=rng.normal(size=(n,4))
    f=rng.normal(size=(n,3))
    p=rng.normal(size=(n,4))
    ref=rng.normal(size=(n,3))
    delayed=rng.normal(size=(n,4))
    y=(x[:,0]+rng.normal(size=n)>0).astype(int)
    result=benchmark(x,y,f,p,ref,delayed,rounds=8,threads=1,device="cpu")
    assert result["evaluated_markets"]==180
    assert not result["promotion_allowed"]
    assert set(result["pooled"])=={"snapshot_xgb","v18_futures_xgb","positioning_xgb",
        "reference_xgb","full_xgb","delayed_full_xgb","full_logistic","tuned"}


def test_unordered_daily_rows_keep_duplicate_evidence_until_global_merge():
    name="BTCUSDT-metrics-2026-07-01.zip"
    head="create_time,symbol,"+",".join(METRIC_COLUMNS)
    raw=zipped(name[:-4]+".csv",head+"\n"+
        "2026-07-01 00:10:00,BTCUSDT,100,10000,1,2,3,1\n"+
        "2026-07-01 00:05:00,BTCUSDT,101,10000,1,2,3,1\n"+
        "2026-07-01 00:05:00,BTCUSDT,102,10000,1,2,3,1\n"+
        "2026-07-01 00:15:00,BTCUSDT,103,10000,1,2,3,1\n"+
        "2026-07-01 00:15:00,BTCUSDT,103,10000,1,2,3,1\n")
    t,a=parse_metrics(raw,name,date(2026,7,1))
    assert len(t)==5 and np.all(np.diff(t)>=0)
    t,a,info=merge_metrics([(t,a)])
    assert a[:,0].tolist()==[100.,103.]
    assert info["conflicting_timestamps"]==1
    assert info["identical_duplicate_timestamps"]==1


def test_header_only_metrics_are_missing_observations():
    name="BTCUSDT-metrics-2026-07-01.zip"
    raw=zipped(name[:-4]+".csv","create_time,symbol,"+",".join(METRIC_COLUMNS)+"\n")
    t,a=parse_metrics(raw,name,date(2026,7,1))
    assert t.shape==(0,) and a.shape==(0,6)
    with pytest.raises(ValueError,match="no unambiguous"):
        merge_metrics([(t,a)])
    t,a,info=merge_metrics([(t,a),(np.array([1],dtype=np.int64),np.ones((1,6)))])
    assert t.tolist()==[1]
