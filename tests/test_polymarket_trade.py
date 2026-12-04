from decimal import Decimal
import pytest
from kalshi_edge.bootstrap.polymarket_trade import build_order, position_summary

def test_buy_down_uses_complementary_yes_price():
    order, estimate = build_order("round", True, "buy", "down", "shares", "2", ".30", ".01", ".01")
    assert order["intent"] == "ORDER_INTENT_BUY_SHORT"
    assert order["price"]["value"] == "0.70"
    assert order["tif"] == "TIME_IN_FORCE_IMMEDIATE_OR_CANCEL"
    assert estimate["quantity"] == 2

def test_sell_up_when_up_is_short():
    order, _ = build_order("round", False, "sell", "up", "shares", "2", ".30", ".01", ".01")
    assert order["intent"] == "ORDER_INTENT_SELL_SHORT"
    assert order["price"]["value"] == "0.70"

def test_budget_and_quantity_steps():
    _, estimate = build_order("round", True, "buy", "up", "dollars", "1", ".51", ".1", ".01")
    assert Decimal(str(estimate["quantity"])) % Decimal(".1") == 0
    assert estimate["estimated_total"] <= 1
    with pytest.raises(ValueError):
        build_order("round", True, "buy", "up", "shares", "1", ".511", ".1", ".01")

def test_position_is_signed_and_never_assumes_available_shares():
    assert position_summary({"positions":{"round":{"netPositionDecimal":"-2.5","qtyAvailableDecimal":"2"}}},"round",True)=={"side":"down","shares":2.5,"available":2.0}
    with pytest.raises(ValueError):
        position_summary({"positions":{"round":{"netPositionDecimal":"1"}}},"round",True)
