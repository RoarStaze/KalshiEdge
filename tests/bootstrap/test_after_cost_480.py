from dataclasses import replace
from decimal import Decimal as D

from kalshi_edge.bootstrap import after_cost_480 as m
from kalshi_edge.bootstrap.market_residual_480 import Row, quote_scenario


def rows(n):
    return [Row(i*900*10**9, (i*900+600)*10**9, .75, .77, .8, .84, 1., 0) for i in range(n)]


def test_optimism_fit_is_one_sided_and_zero_when_no_entry():
    r = rows(1)[0]
    assert m.fit([r]*20)[0] == D(".42")
    assert m.fit([replace(r,y=1)])[0] == 0
    assert m.fit([replace(r,risk=0)]) == (0,0)


def test_future_labels_change_economics_but_not_decisions_or_fit():
    data = rows(370)
    a = m.evaluate(data)
    b = m.evaluate(data[:-100]+[replace(r,y=1) for r in data[-100:]])
    assert a["status"] == "INSUFFICIENT_MATCHED_HISTORY"  # underlying folds require both fit classes
    data = [replace(r,y=int(i%5==0)) for i,r in enumerate(data)]
    a = m.evaluate(data)
    b = m.evaluate(data[:-100]+[replace(r,y=1) for r in data[-100:]])
    assert a["folds"][0]["haircut"] == b["folds"][0]["haircut"]
    assert a["pooled"]["corrected"]["entries"] == b["pooled"]["corrected"]["entries"] == 0
    assert a["pooled"]["corrected"]["net_per_market"] == 0
    ref = quote_scenario(data[-100:], [r.incumbent for r in data[-100:]])
    assert a["pooled"]["original"]["net_dollars"] == ref["net_dollars"]
    assert a["pooled"]["original"]["net_dollars"] < b["pooled"]["original"]["net_dollars"]
