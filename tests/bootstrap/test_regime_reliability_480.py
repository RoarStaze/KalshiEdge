from dataclasses import replace

import numpy as np

from kalshi_edge.bootstrap import regime_reliability_480 as m


def rows(n):
    # Confidence and regime are independent. Strong structural agreement wins,
    # weak agreement loses; half of each regime clears the incumbent gate.
    out = []
    for i in range(n):
        strong = i % 4 < 2
        p = .80 if i % 2 == 0 else .65
        out.append(m.RegimeRow(i*900*10**9, (i*900+600)*10**9,
                               .60, .62, .95 if strong else .35, p, 1.,
                               int(strong), str(i), .0001, .002 if strong else -.002, 1.))
    return out


def test_matched_coverage_rewards_regime_evidence():
    report = m.evaluate(rows(370))
    assert report["status"] == "HISTORICAL_DEVELOPMENT"
    assert report["markets"] == 100
    pooled = report["pooled"]
    assert pooled["incumbent"]["qualified"] == 50
    assert pooled["incumbent"]["correct"] == 25
    for name in ("logistic", "tree"):
        assert pooled[name]["matched"]["qualified"] == 50
        assert pooled[name]["matched"]["correct"] == 50


def test_future_labels_do_not_change_selection_or_scores():
    data = rows(370)
    a = m.evaluate(data)
    b = m.evaluate(data[:-100] + [replace(r, y=1-r.y) for r in data[-100:]])
    for name in ("confidence_only", "logistic", "tree"):
        assert a["folds"][0]["models"][name]["score_sha256"] == b["folds"][0]["models"][name]["score_sha256"]
        assert a["folds"][0]["models"][name]["matched"]["correct"] + b["folds"][0]["models"][name]["matched"]["correct"] == 50


def test_reliability_never_flips_direction():
    r = rows(1)[0]
    below = replace(r, incumbent=.2)
    assert np.allclose(m.directional_probabilities([r, below], [.2, .2]), [.5, .5])
    assert np.allclose(m.directional_probabilities([r, below], [.9, .9]), [.9, .1])


def test_coinflip_veto_never_rescued():
    data = rows(370)
    data[-1] = replace(data[-1], risk=0, structural=.99)
    assert m.allowed(data[-1]) is False
    report = m.evaluate(data)
    assert report["folds"][0]["allowed"] == 99


def test_insufficient_history():
    assert m.evaluate(rows(100))["status"] == "INSUFFICIENT_MATCHED_HISTORY"
