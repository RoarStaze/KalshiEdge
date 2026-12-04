from decimal import Decimal
from types import SimpleNamespace as N

import pytest

from kalshi_edge.bootstrap.brain_failure_audit import audit, collect


def final(ticker, close, p=.8, side='ABOVE', risk=1., bid=.50, ask=.55):
    return N(market_ticker=ticker, scheduled_ts_ns=close-480_000_000_000,
             checkpoint_seconds=480, prediction_ts_ns=close-480_000_000_000,
             p_yes=p, forecast=side, coin_flip_risk_z=risk,
             kalshi_yes_bid=bid, kalshi_yes_ask=ask)


def settlement(receipt, y):
    return N(fetched_ts_ns=receipt, result='yes' if y else 'no')


def fee(price, count):
    return Decimal('.03')


def test_exclusion_before_settlement_read():
    n=1_000_000_000
    finals=[final('ok', 1000*n), final('reserved', 2000*n),
            final('future', 4000*n), final('late', 1500*n), final('missing', 1200*n),
            final('invalid', 1300*n)]
    visited=[]
    def load(f):
        visited.append(f.market_ticker)
        if f.market_ticker=='invalid':
            raise ValueError('bad settlement')
        return {'ok':settlement(1100*n, 1), 'late':settlement(3000*n, 0)}.get(f.market_ticker)
    rows, counts=collect(finals, 3000*n, [{'first_close_ns':2000*n,'last_close_ns':2100*n}], load, fee)
    assert set(visited)=={'ok','late','missing','invalid'}
    assert len(rows)==1
    assert counts=={'reserved':1,'outside_cutoff':1,'late_or_invalid_receipt':1,'missing_settlement':1,'invalid_settlement':1,'included':1}


def test_requires_protection_manifest():
    with pytest.raises(ValueError, match='protected'):
        collect([], 10, [], lambda f: pytest.fail('read'), fee)


def test_aggregate_gate_ties_and_costs():
    n=1_000_000_000
    finals=[final('win', 1000*n),final('loss', 2000*n),
            final('skip', 3000*n,.5,'SKIP',.1),
            final('down', 4000*n,.1,'BELOW',2.,.70,.80)]
    outcomes={'win':1,'loss':0,'skip':0,'down':0}
    rows,_=collect(finals, 6000*n,[{'first_close_ns':7000*n,'last_close_ns':8000*n}],
                   lambda f:settlement(f.scheduled_ts_ns+481*n,outcomes[f.market_ticker]),fee)
    result=audit(rows)
    overall=result['overall']
    assert overall['markets']==4 and overall['directional_calls']==3 and overall['directional_wrong']==1
    assert overall['qualified']==3 and overall['qualified_accuracy']==pytest.approx(2/3)
    assert overall['coverage']==.75
    assert overall['brier']==pytest.approx((.04+.64+.25+.01)/4)
    assert overall['quote_scenario']['entries']==3
    assert overall['quote_scenario']['net_dollars']==pytest.approx(.51)
    assert result['slices']['quote_agreement']['opposite']['markets']==1
    assert result==audit(list(reversed(rows)))
