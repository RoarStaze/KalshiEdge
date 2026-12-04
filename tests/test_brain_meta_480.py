from dataclasses import replace
from types import SimpleNamespace as N
import numpy as np
import pytest
from kalshi_edge.bootstrap import brain_meta_480 as m


def rows(n):
    return [m.Row((i+1)*900*m.NS, (i+1)*900*m.NS+600*m.NS, .55, .57, .75, .3 if i%2 else 2., int(i%2==0), str(i)) for i in range(n)]


def test_receipt_purge_and_disjoint_blocks():
    data = rows(500)
    data[0] = replace(data[0], receipt=data[-1].ts)
    blocks = list(m.folds(data))
    assert blocks
    seen = set()
    for fit, cal, test in blocks:
        assert len(fit)>=200 and len(cal)==60 and len(test)==100
        assert max(r.receipt for r in fit)<cal[0].ts-m.EMBARGO
        assert max(r.receipt for r in cal)<test[0].ts-m.EMBARGO
        assert '0' not in {r.ticker for r in fit+cal}
        assert not seen.intersection(r.ticker for r in test)
        seen.update(r.ticker for r in test)


def test_residual_predictions_independent_of_outer_labels():
    fit, cal, test = next(m.folds(rows(500)))
    a = m.predict(fit, cal, test)
    b = m.predict(fit, cal, [replace(r,y=1-r.y) for r in test])
    assert set(a)=={'incumbent','midpoint','intercept','ridge_residual','tree_residual'}
    for name in a:
        assert np.allclose(a[name],b[name])
        assert np.all((a[name]>=0)&(a[name]<=1))
    y=np.array([r.y for r in test])
    for name in ('ridge_residual','tree_residual'):
        assert np.mean((a[name]-y)**2)<np.mean((a['incumbent']-y)**2)


def test_loader_excludes_reserved_before_reading_settlement():
    def f(i):
        return N(market_ticker=str(i),scheduled_ts_ns=i*900*m.NS-480*m.NS,checkpoint_seconds=480,prediction_ts_ns=i*900*m.NS-480*m.NS,p_yes=.8,coin_flip_risk_z=1.,kalshi_yes_bid=.6,kalshi_yes_ask=.65)
    visited=[]
    def load(x):
        visited.append(x.market_ticker)
        return N(result='yes',fetched_ts_ns=1801*m.NS if x.market_ticker=='2' else 901*m.NS)
    data,counts=m.collect([f(1),f(2),f(3)], 2700*m.NS,[dict(first_close_ns=1800*m.NS,last_close_ns=1800*m.NS)],load)
    assert visited==['1'] and len(data)==1 and counts['reserved']==1 and counts['outside_cutoff']==1
    with pytest.raises(ValueError,match='protected'):
        m.collect([],2700*m.NS,[],load)
