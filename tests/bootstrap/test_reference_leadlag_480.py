from dataclasses import replace
import math

from kalshi_edge.bootstrap import reference_leadlag_480 as m
from kalshi_edge.bootstrap.market_residual_480 import Row

NS=10**9


def row(i=1):
    t=i*900*NS
    return Row(t,t+600*NS,.49,.51,.5,.5,1.,int(i%2==0),f"KXBTC15M-{i}")


def logs(r):
    out=[]
    for i in range(34):
        t=r.ts-(33-i)*NS
        out.append(dict(market_ticker=r.ticker,prediction_ts_ns=t,
            status="OK",market_stream_epoch=1,model_hash="model",fusion_hash=None,
            p_yes=r.incumbent,kalshi_yes_bid=r.bid,kalshi_yes_ask=r.ask,
            feed_quality=dict(healthy=True,kalshi_stale_seconds=.5),
            btc_reference=100000.+i*2,brti_value=100020.+i,
            binance_source_ts_ns=t-NS,brti_source_ts_ns=t-NS))
    return out


def test_extract_matches_exact_locked_checkpoint():
    r=row()
    records=logs(r)
    f=m.extract(r,records,"model",None)
    assert f is not None and len(f)==len(m.FEATURES)==8
    assert all(math.isfinite(x) for x in f)
    assert abs(f[0]-10000*math.log(records[-1]["brti_value"]/records[-1]["btc_reference"]))<1e-9
    assert f[4]>0
    assert m.extract(r,records[:-1],"model",None) is None
    assert m.extract(r,records[:-1]+[{**records[-1],"p_yes":.6}],"model",None) is None


def test_future_rows_do_not_affect_features():
    r=row()
    records=logs(r)
    future={**records[-1],"prediction_ts_ns":r.ts+NS,"btc_reference":1.}
    assert m.extract(r,records,"model",None)==m.extract(r,records+[future],"model",None)


def test_reject_duplicate_reconnect_and_stale_source():
    r=row()
    records=logs(r)
    assert m.extract(r,records+[records[-5]],"model",None) is None
    for change in (dict(market_stream_epoch=2),dict(brti_source_ts_ns=r.ts+1),
                   dict(binance_source_ts_ns=r.ts-20*NS),dict(model_hash="other")):
        assert m.extract(r,records[:-1]+[{**records[-1],**change}],"model",None) is None
    assert m.extract(r,records[:15]+records[20:],"model",None) is None


def test_reject_out_of_order_sources_and_revised_values():
    r=row()
    records=logs(r)
    altered={**records[-1],"binance_source_ts_ns":records[-2]["binance_source_ts_ns"]}
    assert m.extract(r,records[:-1]+[altered],"model",None) is None


def test_dynamic_beats_static_control_on_synthetic_signal():
    rows=[row(i+1) for i in range(370)]
    vectors=[[0.,1. if r.y else -1.]+[0.]*6 for r in rows]
    report=m.evaluate(rows,vectors)
    assert report["markets"]==100
    assert report["pooled"]["dynamic"]["brier"] < report["pooled"]["static"]["brier"]
    assert report["active_blocks"]==1
    altered=rows[:-1]+[replace(rows[-1],y=1-rows[-1].y)]
    other=m.evaluate(altered,vectors)
    assert report["folds"][0]["prediction_sha256"]==other["folds"][0]["prediction_sha256"]


def test_no_dynamic_signal_falls_back():
    rows=[row(i+1) for i in range(370)]
    report=m.evaluate(rows,[[0.]*8 for r in rows])
    assert report["active_blocks"]==0
    assert report["pooled"]["selected"]==report["pooled"]["incumbent"]


def test_insufficient_history_never_fits():
    rows=[row(i+1) for i in range(80)]
    assert m.evaluate(rows,[[0.]*8 for r in rows])["status"]=="INSUFFICIENT_MATCHED_LEADLAG_HISTORY"
