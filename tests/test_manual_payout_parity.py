from decimal import Decimal
from kalshi_edge.trading.manual_trade import ManualTrader
from kalshi_edge.bootstrap.manual_trade_ui import SCRIPT

def test_two_dollar_payout_matches_same_side_quote():
    book={"orderbook_fp":{"yes_dollars":[["0.54","100"]],"no_dollars":[["0.43","100"]]}}
    market={"market":{"status":"active","fractional_trading_enabled":True}}
    args=(Decimal("100"),"BUY")
    up=ManualTrader.size_order(None,*args,"UP","DOLLARS",Decimal("2"),Decimal("0"),book,market)
    down=ManualTrader.size_order(None,*args,"DOWN","DOLLARS",Decimal("2"),Decimal("0"),book,market)
    assert Decimal(up["maximum_payout"]) == Decimal("3.40")
    assert Decimal(down["maximum_payout"]) == Decimal("4.18")
    for q in (up,down):
        assert Decimal(q["amount_estimate"]) <= Decimal("2")
        assert Decimal(q["maximum_payout"]) == Decimal(q["count"])

def test_manual_preview_resets_auto_label_and_uses_fee_inclusive_odds():
    assert 'if(!autoSelected)shown("manual-payout-label","Max payout");' in SCRIPT
    assert 'shown("manual-odds",feeInclusiveOdds(value));' in SCRIPT
    assert 'shown("manual-payout",money(value.maximum_payout));' in SCRIPT
    assert '||autoSelected||value.action!==action' in SCRIPT
