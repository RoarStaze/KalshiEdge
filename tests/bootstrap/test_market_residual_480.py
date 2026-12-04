from dataclasses import replace

import numpy as np
import pytest

from kalshi_edge.bootstrap import market_residual_480 as m


def rows(n):
    return [m.Row(i*900*10**9, (i*900+500)*10**9, .48, .52, .8 if i%2 else .2,
                  .72 if i%2 else .28, 1., i%2) for i in range(n)]


def test_fold_uses_strictly_earlier_receipts_and_never_fits_test_labels():
    data = rows(370)
    data[0] = replace(data[0], receipt=10**18)
    fit, cal, test = next(m.folds(data))
    assert max(r.receipt for r in fit) < cal[0].ts - m.EMBARGO_NS
    assert max(r.receipt for r in cal) < test[0].ts - m.EMBARGO_NS
    a = m.predict(fit, cal, test)
    b = m.predict(fit, cal, [replace(r, y=1-r.y) for r in test])
    assert set(a) == {"market", "structural", "incumbent", "market_logistic", "residual_logistic", "residual_tree"}
    for name in a:
        np.testing.assert_allclose(a[name], b[name])
    assert a["residual_logistic"][1] > a["residual_logistic"][0]


def test_entry_cost_uses_correct_ask_and_veto():
    r = replace(rows(1)[0], bid=.2, ask=.24, y=0)
    assert m.quote_scenario([r],[.1])["assumed_entries"] == 1
    assert 0 < m.quote_scenario([r],[.1])["net_dollars"] < .20
    assert m.quote_scenario([r],[.19])["assumed_entries"] == 0
    assert m.quote_scenario([replace(r,risk=.1)],[.1])["assumed_entries"] == 0


def test_equal_paired_scores_have_zero_interval():
    assert m._paired_interval(np.zeros(100)) == {"mean":0., "interval95":[0.,0.]}


def test_disagreements_separate_raw_sides_gates_and_economics():
    base = rows(1)[0]
    batch = [replace(base, ticker="A", incumbent=.8, bid=.18, ask=.22, y=1),
             replace(base, ticker="B", incumbent=.6, bid=.18, ask=.22, y=0),
             replace(base, ticker="C", incumbent=.9, bid=.49, ask=.51, risk=.1),
             replace(base, ticker="D", incumbent=.72, bid=.62, ask=.66, y=0)]
    audit = m.disagreements(batch, details=True)
    opposite = audit["direction"]["opposite"]
    assert opposite["markets"] == 2
    assert opposite["model_direction_correct"] == opposite["market_direction_correct"] == 1
    assert opposite["assumed_entries"] == 1
    assert audit["gate"]["both_opposite"]["markets"] == 1
    assert audit["gate"]["market_only"]["market_issued_correct"] == 1
    assert audit["gate"]["model_only"]["model_issued_correct"] == 0
    assert audit["direction"]["neutral"]["markets"] == 1
    assert [r["ticker"] for r in audit["changed_markets"]] == ["A","B","D"]
    assert sum(g["net_dollars"] for g in audit["gate"].values()) == pytest.approx(
        m.quote_scenario(batch,[r.incumbent for r in batch])["net_dollars"])
