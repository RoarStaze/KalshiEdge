from dataclasses import replace

from kalshi_edge.bootstrap import regime_experts_480 as m
from kalshi_edge.bootstrap.regime_reliability_480 import RegimeRow


def rows(n, offset=0, invert=False):
    out = []
    for i in range(offset, offset+n):
        high = i % 2 == 0
        above = i % 4 < 2
        # High-vol forecasts always right; low-vol forecasts half right.
        correct = high or i % 8 in (1, 3)
        if invert:
            correct = not correct
        y = int(above == correct)
        out.append(RegimeRow(i*900*10**9, (i*900+600)*10**9,
                             .59, .61, .8 if above else .2,
                             .8 if above else .2, 1., y, str(i),
                             .0002 if high else .0001, .001, 1.))
    return out


def test_specialists_need_independent_validation():
    fit = rows(240)
    cal = rows(60, 240)
    policy = m.fit_policy(fit, cal)
    assert policy["active"]
    test = rows(100, 300)
    p = m.predict(policy, test)
    assert p[0] > .8 and p[1] < .8
    assert p[2] < .2 and p[3] > .2
    assert max(abs(q-r.incumbent) for q,r in zip(p,test)) <= .040000001


def test_opposite_calibration_rejects_experts():
    # Reverse the signs of the actual correctness residuals, not merely
    # the binary labels: high vol 22/30 correct (< .8), low vol 30/30
    # correct (> .8), pooled 52/60 correct (> .8).
    cal = [replace(r, y=int((r.incumbent > .5) == (i % 8 != 0)))
           for i,r in enumerate(rows(60, 240))]
    policy = m.fit_policy(rows(240), cal)
    test = rows(100, 300)
    assert not policy["active"]
    assert m.predict(policy, test) == [r.incumbent for r in test]


def test_inverted_labels_can_still_validate_negative_corrections():
    policy = m.fit_policy(rows(240), rows(60, 240, invert=True))
    assert policy["active"]
    assert "high_vol" not in policy["active"]
    assert all(e["delta"] < 0 for e in policy["active"].values())


def test_sparse_calibration_falls_back_exactly():
    policy = m.fit_policy(rows(240), rows(8, 240))
    assert m.predict(policy, rows(8, 248)) == [r.incumbent for r in rows(8, 248)]


def test_test_labels_do_not_change_policy_predictions():
    data = rows(370)
    a = m.evaluate(data)
    b = m.evaluate(data[:-100]+[replace(r,y=1-r.y) for r in data[-100:]])
    assert a["markets"] == b["markets"] == 100
    assert a["folds"][0]["prediction_sha256"] == b["folds"][0]["prediction_sha256"]
    assert a["folds"][0]["policy"] == b["folds"][0]["policy"]


def test_veto_and_neutral_probability_preserved():
    policy = m.fit_policy(rows(240), rows(60, 240))
    test = [replace(rows(1)[0],risk=0),replace(rows(1)[0],incumbent=.5)]
    assert m.predict(policy,test) == [.8,.5]


def test_matched_coverage_same_and_insufficient_history():
    report = m.evaluate(rows(370))
    assert report["pooled"]["incumbent_matched"]["qualified"] == report["pooled"]["expert_matched"]["qualified"]
    assert m.evaluate(rows(100))["status"] == "INSUFFICIENT_MATCHED_HISTORY"
