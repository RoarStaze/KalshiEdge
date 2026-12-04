"""Regression: predictor addition cannot remove existing exchange/market assets."""
from kalshi_edge.bootstrap.site_pages import render_site_page, render_market_selector
from kalshi_edge.bootstrap.dashboard_ui import PAGE
from kalshi_edge.bootstrap.round_price_ui import integrate_round_price_hero
from kalshi_edge.bootstrap.manual_trade_ui import integrate_manual_trade
from kalshi_edge.bootstrap.api_credentials_ui import integrate_api_credentials
from kalshi_edge.bootstrap.scalp_paper_ui import integrate_paper_scalp
from kalshi_edge.bootstrap.btc_quote_momentum import integrate_quote_momentum
from kalshi_edge.bootstrap.polymarket_ui import render_polymarket_page


def test_preserves_venue_icons_and_adds_predictor_as_sibling():
    template = integrate_paper_scalp(integrate_api_credentials(
        integrate_manual_trade(integrate_round_price_hero(PAGE))))
    page = integrate_quote_momentum(render_site_page(template, "trade"))
    original = render_market_selector("bitcoin")
    assert original[:-6] in page
    assert page.index('data-exchange-selected="kalshi"') < page.index('data-market-selected="bitcoin"') < page.index('id="predictor-picker"')
    assert 'href="/polymarket"' in page
    assert 'picker-icon-predictor' in page
    assert 'id="btc-momentum"' in page
    assert 'CONTRACT PRICE MOMENTUM' in page
    assert 'CONTRACT PRICE REVERSAL RISK' in page
    assert 'kalshiedge:joint-momentum' in page
    assert 'id="cheap-reversal-panel"' in page
    assert 'href="/strat"' not in page
    poly = render_polymarket_page(template)
    assert 'data-exchange-selected="polymarket"' in poly
    assert 'id="predictor-picker"' not in poly
    assert 'id="cheap-reversal-panel"' not in poly
    assert 'href="/trade"' in poly
