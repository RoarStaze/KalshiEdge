import json
from types import SimpleNamespace
import numpy as np
import math
import pytest

from kalshi_edge.bootstrap.cheap_reversal_v2 import (
    _metrics, causal_vector, evaluate, examples_for_market, stable_scale, price_band, quoted_policy
)

NS = 10**9

def snapshot(close, seconds=240, *, ticker="KXBTC15M-TEST", side="UP",
             ask=.05, brti=100000., probability=.15, epoch=1):
    ts=close-seconds*NS
    yes=side=="UP"
    return dict(market_ticker=ticker, prediction_ts_ns=ts, seconds_remaining=seconds,
                status="OK", feed_quality={"healthy":True}, model_hash="base", market_stream_epoch=epoch,
                strike=100000., brti_value=brti, brti_source_ts_ns=ts,
                p_yes=probability if yes else 1-probability,
                p_no=1-probability if yes else probability,
                kalshi_yes_bid=ask-.01 if yes else 1-ask,
                kalshi_yes_ask=ask if yes else 1-ask+.01,
                kalshi_yes_bid_depth=10., kalshi_yes_ask_depth=10.,
                kalshi_taker_signed_volume_10s=3., kalshi_taker_total_volume_10s=10.)

def test_causal_lags_ignore_future_other_market_and_epoch():
    close=900*NS
    now=snapshot(close)
    previous=snapshot(close,245,ask=.03,brti=99990.)
    baseline=causal_vector(now,[])
    valid=causal_vector(now,[previous])
    assert valid != baseline
    assert causal_vector(now,[dict(previous, market_stream_epoch=0)]) == baseline
    assert causal_vector(now,[dict(previous, market_ticker="KXBTC15M-OTHER")]) == baseline
    assert causal_vector(now,[snapshot(close,235)]) == baseline
    assert causal_vector(now,[dict(previous, brti_source_ts_ns=now["prediction_ts_ns"]+NS)]) != valid
    assert all(math.isfinite(x) for x in valid)

def test_direction_symmetry():
    close=900*NS
    up=snapshot(close, brti=100010.)
    down=snapshot(close,side="DOWN",brti=99990.)
    down["kalshi_taker_signed_volume_10s"]=-3.
    before_up=snapshot(close,245,ask=.03,brti=100000.)
    before_down=snapshot(close,245,side="DOWN",ask=.03,brti=100000.)
    assert causal_vector(up,[before_up]) == pytest.approx(causal_vector(down,[before_down]),abs=1e-8)

def test_outcomes_and_bucket_deduplication():
    close=900*NS
    rows=[snapshot(close,240),snapshot(close,239),snapshot(close,225,side="DOWN")]
    examples=examples_for_market(rows,close=close,strike=100000.,actual="ABOVE")
    assert len(examples)==2
    assert [e.won for e in examples]==[1,0]
    assert examples[0].ts==rows[0]["prediction_ts_ns"]
    assert not examples_for_market(rows,close=close,strike=1.,actual="ABOVE")

def test_stable_scaling_and_price_bands():
    mean,scale=stable_scale([[1.,.05],[1.,.05],[1.,.05]],[1.,1.,1.])
    assert list(scale)==[1.,1.]
    assert price_band(.0001)=="<=5c"
    assert price_band(.05)=="<=5c"
    assert price_band(.0501)=="5-10c"
    assert price_band(.2)=="15-20c"

def test_economics_one_entry_per_market_and_depth():
    close=900*NS
    rows=[snapshot(close,240),snapshot(close,225,ask=.06)]
    es=examples_for_market(rows,close=close,strike=100000.,actual="ABOVE")
    report=quoted_policy(es,[.2,.9],fee=.01,hurdle=.02)
    assert report["entries"]==1
    assert report["hypothetical_net_dollars"]==pytest.approx(.94)
    assert report["verified_fills"] is False
    rows[0]["kalshi_yes_ask_depth"]=0.
    es=examples_for_market(rows,close=close,strike=100000.,actual="ABOVE")
    assert quoted_policy(es,[.2,.9],fee=.01,hurdle=.02)["hypothetical_net_dollars"]==pytest.approx(.93)

def test_matched_models_and_protected_market_exclusion():
    es=[]
    for i in range(120):
        close=(i+1)*900*NS
        r=snapshot(close,ticker=f"KXBTC15M-T{i}",probability=.30 if i%3==0 else .08)
        es.extend(examples_for_market([r],close=close,strike=100000.,actual="ABOVE" if i%3==0 else "BELOW"))
    report=evaluate(es,reserved=lambda close:close<=10*900*NS,fee=.01,threads=1)
    assert report["market_counts"]=={"train":66,"calibration":22,"development_test":22}
    assert report["protected_markets_used"]==0
    assert set(report["models"])=={"standard","v1_refit","v2_xgboost"}
    assert all(m["metrics"]["observations"]==22 for m in report["models"].values())
    assert report["status"]=="DEVELOPMENT_ONLY"
    assert json.loads(json.dumps(report, allow_nan=False)) == report


def test_float32_probability_metrics_are_json_serializable():
    es = [SimpleNamespace(ticker="A", won=1), SimpleNamespace(ticker="A", won=0),
          SimpleNamespace(ticker="B", won=0)]
    ps = np.array([.25, .125, .5], dtype=np.float32)
    metrics = _metrics(es, ps)
    assert type(metrics["brier"]) is float
    assert type(metrics["mean_probability"]) is float
    assert json.loads(json.dumps(metrics, allow_nan=False)) == metrics
    assert metrics["brier"] == pytest.approx(.26953125)
    assert metrics["mean_probability"] == pytest.approx(.34375)
