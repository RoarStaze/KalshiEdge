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
    assert 'shown("manual-payout","+"+money(value.maximum_payout));' in SCRIPT
    assert '(100*debit/payout).toLocaleString("en-US",{maximumFractionDigits:2})' in SCRIPT
    assert '||autoSelected||value.action!==action' in SCRIPT


def test_fast_polling_and_constant_payout_label():
    assert 'Last AutoTrade max payout' not in SCRIPT
    assert 'setInterval(refreshMarket,1000)' in SCRIPT
    assert 'if(marketBusy)' in SCRIPT
    assert 'value.buy_preview' in SCRIPT

def test_47_vs_48_cent_payout():
    market={"market":{"status":"active","fractional_trading_enabled":True}}
    for ask,expected in (("0.47","4.10"),("0.48","4.02")):
        book={"orderbook_fp":{"yes_dollars":[[str(Decimal("1")-Decimal(ask)),"100"]],"no_dollars":[["0.50","100"]]}}
        q=ManualTrader.size_order(None,Decimal("100"),"BUY","DOWN","DOLLARS",Decimal("2"),Decimal("0"),book,market)
        assert Decimal(q["maximum_payout"])==Decimal(expected)
