import numpy as np
import pytest
from kalshi_edge.bootstrap.xgb_v12 import NS, COLUMNS, micro_features, run_experiment


def bars(n=301):
    t=np.arange(n,dtype=np.int64)*NS
    p=100.+np.arange(n)*.01
    a=np.column_stack([p,p+.01,p-.01,p+.005,np.ones(n),np.full(n,2.),np.full(n,.6)])
    return t,a


def test_no_future_or_unfinished_bar_consumed():
    t,a=bars()
    cutoff=300*NS
    f= micro_features(t,a,cutoff)
    a[-1]=[100000,100001,99999,100000,999,999,999]
    assert f==micro_features(t,a,cutoff)
    assert f["w300_coverage"]==1.
    assert f["w300_last_age_s"]==0.
    assert f["w300_signed_flow"]==pytest.approx(.2)


def test_gaps_and_empty_windows_are_explicit():
    t,a=bars()
    keep=np.arange(len(t))%2==0
    f=micro_features(t[keep],a[keep],300*NS)
    assert f["w300_coverage"]==.5
    assert f["w300_adjacent_fraction"]==0.
    assert f["w300_rv_bps"]==0.
    empty=micro_features(t[:0],a[:0],300*NS)
    assert empty["w300_coverage"]==0.
    assert empty["w300_last_age_s"]==300.
    assert np.isfinite(list(empty.values())).all()


def test_invalid_archive_rejected():
    t,a=bars()
    with pytest.raises(ValueError):
        micro_features(t[::-1],a,300*NS)
    a[0,4]=-1
    with pytest.raises(ValueError):
        micro_features(t,a,300*NS)


def test_paired_walk_forward():
    rng=np.random.default_rng(12)
    n=600
    x=rng.normal(size=(n,3))
    m=rng.normal(size=(n,3))
    y=(m[:,0]+x[:,0]>0).astype(int)
    report=run_experiment(x,y,m,["w300_rv_bps","w300_signed_flow","w300_coverage"],rounds=8,threads=1)
    assert report["evaluated_markets"]==180
    assert report["promotion_allowed"] is False
    assert set(report["pooled"])=={"binary_xgb","micro_price","micro_flow","micro_full","micro_only","tuned_micro"}
    assert report["matched_coverage"]["micro_full"]["0.40"]["selected"]==72
    assert len(report["folds"])==3


def test_midnight_window_and_hash_check(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq
    from datetime import datetime,timezone,timedelta
    from kalshi_edge.bootstrap.provenance import sha256_file
    from kalshi_edge.bootstrap.types import FeatureRow
    from kalshi_edge.bootstrap.xgb_v12 import load_micro
    midnight=datetime(2026,1,2,tzinfo=timezone.utc)
    cutoff=int(midnight.timestamp())*NS+150*NS
    t,a=bars(300)
    t=t+cutoff-300*NS
    hashes={}
    for date,sl in ((midnight.date()-timedelta(days=1),slice(0,150)),(midnight.date(),slice(150,300))):
        rel=f"normalized/binance/1s/BTCUSDT-1s-{date.isoformat()}.parquet"
        path=tmp_path/rel
        path.parent.mkdir(parents=True,exist_ok=True)
        data={"ts_ns":t[sl],**{k:a[sl,i] for i,k in enumerate(COLUMNS)}}
        pq.write_table(pa.table(data),path)
        hashes[rel]=sha256_file(path)
    row=FeatureRow(market_ticker="KXBTC15M-TEST",checkpoint_ts_ns=cutoff,label_yes=1,
                   features={"seconds_remaining":480.},source_max_ts_ns={})
    x,names,audit=load_micro(tmp_path,[row],hashes)
    assert audit["archive_days"]==2
    assert x[0,names.index("w300_coverage")]==1.
    hashes[next(iter(hashes))]="0"*64
    with pytest.raises(ValueError,match="provenance"):
        load_micro(tmp_path,[row],hashes)
