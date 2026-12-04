from dataclasses import replace

from kalshi_edge.bootstrap import temporal_reliability_480 as m
from kalshi_edge.bootstrap.market_residual_480 import Row, EMBARGO_NS

STEP = 900 * 10**9


def rows(n):
    # 80% confident forecasts with an alternating direction; all correct.
    return [Row(i*STEP, i*STEP+600*10**9, .49, .51, .5,
                .8 if i%2==0 else .2, 1., int(i%2==0), str(i))
            for i in range(n)]


def test_recent_correctness_increases_confidence_bounded():
    data = rows(100)
    p, count, weight = m.forecast(data[-1], data[:-1], 24)
    assert count >= 24 and weight >= 12
    assert .16 <= p < .2


def test_recent_errors_reduce_confidence_without_flipping():
    data = rows(100)
    past = [replace(r,y=1-r.y) for r in data[:-1]]
    p, _, _ = m.forecast(data[-1], past, 24)
    assert .2 < p <= .240000001


def test_future_and_delayed_receipts_excluded():
    data = rows(100)
    target = data[-1]
    delayed = replace(data[50],receipt=target.ts-EMBARGO_NS,y=1-data[50].y)
    prior = data[:50]+data[51:-1]
    assert m.forecast(target,prior+[delayed],24) == m.forecast(target,prior,24)
    assert m.forecast(target,prior+[replace(target,y=1-target.y)],24) == m.forecast(target,prior,24)


def test_sparse_and_risk_veto_fallback():
    data = rows(100)
    assert m.forecast(data[-1],data[-4:-1],24)[0] == .2
    assert m.forecast(replace(data[-1],risk=0),data[:-1],24)[0] == .2
    assert m.forecast(replace(data[-1],incumbent=.5),data[:-1],24)[0] == .5


def test_selection_uses_calibration_only():
    data = rows(370)
    a = m.evaluate(data)
    b = m.evaluate(data[:-1]+[replace(data[-1],y=1-data[-1].y)])
    assert a["markets"] == b["markets"] == 100
    assert a["folds"][0]["selected_half_life_hours"] == b["folds"][0]["selected_half_life_hours"]
    assert a["folds"][0]["prediction_sha256"] == b["folds"][0]["prediction_sha256"]
    assert a["pooled"]["incumbent_matched"]["qualified"] == a["pooled"]["temporal_matched"]["qualified"]


def test_insufficient_history():
    assert m.evaluate(rows(100))["status"] == "INSUFFICIENT_MATCHED_HISTORY"


def test_calibration_can_reject_all_adjustments():
    data = rows(300)
    fit = data[:240]
    # At exactly 80% correctness, the incumbent is calibrated. Positive
    # corrections learned from all-correct history should not improve it.
    cal = [replace(r,y=1-r.y) if i%5==0 else r
           for i,r in enumerate(data[240:])]
    selected, _ = m.select(fit, cal)
    assert selected is None
