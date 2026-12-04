from dataclasses import replace
import math

from kalshi_edge.bootstrap import independent_depth_480 as m
from kalshi_edge.bootstrap.market_residual_480 import Row

STEP = 900 * 10**9


def rows(n):
    return [Row((i+1)*STEP, (i+1)*STEP+600*10**9, .49, .51,
                .5, .5, 1., int(i%2==0), f"KXBTC15M-{i}")
            for i in range(n)]


def log(row):
    return dict(market_ticker=row.ticker,prediction_ts_ns=row.ts,
                status="OK",market_stream_epoch=1,model_hash="model",
                fusion_hash=None,p_yes=row.incumbent,
                kalshi_yes_bid=row.bid,kalshi_yes_ask=row.ask,
                feed_quality=dict(healthy=True,kalshi_stale_seconds=.5))


def test_checkpoint_requires_exact_identity_and_fresh_quote():
    r=rows(1)[0]
    assert m.target(r,log(r),"model",None)==(r.ticker,r.ts,
                  dict(side=1,mid=.5,spread=r.ask-r.bid,quote_age=.5))
    for change in (dict(prediction_ts_ns=r.ts+1),dict(model_hash="different"),
                   dict(p_yes=.6),dict(kalshi_yes_ask=.52),
                   dict(fusion_hash="other"),dict(status="SKIP"),
                   dict(feed_quality=dict(healthy=True,kalshi_stale_seconds=4))):
        assert m.target(r,{**log(r),**change},"model",None) is None


def test_duplicate_checkpoint_logs_are_ambiguous():
    r,s=rows(2)
    out,audit=m.match_logs([r,s],[log(r),log(r),log(s)],"model",None)
    assert list(out)==[1]
    assert audit["ambiguous_prediction_logs"]==1


def test_no_missing_or_nonfinite_depth_substitution():
    good={name:0. for name in m.FEATURES}
    assert m.depth_vector(good)==[0.]*len(m.FEATURES)
    assert m.depth_vector({}) is None
    assert m.depth_vector({**good,m.FEATURES[0]:float("nan")}) is None


def cohort(n):
    data=rows(n)
    depth=[[.8 if r.y else -.8]+[0.]*(len(m.FEATURES)-1) for r in data]
    return data,depth


def test_depth_signal_is_tested_against_intercept_control():
    data,depth=cohort(370)
    report=m.evaluate(data,depth)
    assert report["markets"]==100
    p=report["pooled"]
    assert p["depth"]["brier"] < p["control"]["brier"]
    assert p["depth"]["brier"] < p["incumbent"]["brier"]


def test_last_test_label_cannot_change_predictions():
    data,depth=cohort(370)
    a=m.evaluate(data,depth)
    b=m.evaluate(data[:-1]+[replace(data[-1],y=1-data[-1].y)],depth)
    assert a["folds"][0]["prediction_sha256"]==b["folds"][0]["prediction_sha256"]


def test_sparse_matched_cohort_returns_audit_only():
    data,depth=cohort(80)
    assert m.evaluate(data,depth)["status"]=="INSUFFICIENT_MATCHED_DEPTH_HISTORY"


def test_probability_change_is_bounded():
    data,depth=cohort(370)
    q=m.fit_predict(data[:240],depth[:240],data[270:],depth[270:],True)
    assert all(math.isfinite(p) and .42-1e-12<=p<=.58+1e-12 for p in q)
