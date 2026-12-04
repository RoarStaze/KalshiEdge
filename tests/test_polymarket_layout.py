from kalshi_edge.bootstrap.site_pages import render_market_selector, render_site_page
from kalshi_edge.bootstrap.dashboard_ui import PAGE
from kalshi_edge.bootstrap.round_price_ui import integrate_round_price_hero
from kalshi_edge.bootstrap.manual_trade_ui import integrate_manual_trade
from kalshi_edge.bootstrap.api_credentials_ui import integrate_api_credentials
from kalshi_edge.bootstrap.scalp_paper_ui import integrate_paper_scalp
from kalshi_edge.bootstrap.polymarket_ui import render_polymarket_page, render_polymarket_api_page
from html.parser import HTMLParser

class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.ids = {}
        self.scripts = []
        self.in_script = False
        self.feed(html)
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids[a["id"]] = a
        if tag == "script":
            self.in_script = True
    def handle_endtag(self, tag):
        if tag == "script":
            self.in_script = False
    def handle_data(self, data):
        if self.in_script:
            self.scripts.append(data)

def test_exchange_and_market_are_independent():
    kalshi = render_market_selector("bitcoin")
    poly = render_market_selector("polymarket")
    assert 'data-exchange-selected="kalshi"' in kalshi
    assert 'data-exchange-selected="polymarket"' in poly
    assert 'data-market-selected="bitcoin"' in kalshi
    assert 'data-market-selected="bitcoin"' in poly
    for html in (kalshi, poly, render_market_selector("gold"), render_market_selector("weather")):
        assert html.index("data-exchange-selected=") < html.index("data-market-selected=")
    assert 'href="/gold"' in kalshi and 'href="/weather"' in kalshi
    assert 'href="/gold"' not in poly and 'href="/weather"' not in poly
    assert 'href="/trade"' in poly and 'href="/polymarket"' in kalshi
    assert "Polymarket BTC 15M</a>" not in kalshi

def test_trade_page_reuses_real_hero_and_order_panel_without_kalshi_scripts():
    template = integrate_paper_scalp(integrate_api_credentials(
        integrate_manual_trade(integrate_round_price_hero(PAGE))))
    kalshi = Page(render_site_page(template,"trade"))
    html = render_polymarket_page()
    poly = Page(html)
    for name in ("hero-strike","hero-current","hero-delta","hero-countdown","hero-lock-at",
                 "direction","confidence","manual-trade","manual-cash","manual-portfolio",
                 "manual-up","manual-down","manual-auto","manual-submit","manual-amount",
                 "manual-sell","manual-buy","scalp-reversal-risk","scalp-flip-alert"):
        assert name in kalshi.ids and name in poly.ids, name
    for name in ("manual-submit","manual-auto","manual-auto-arm","manual-amount","manual-buy","manual-sell"):
        assert "disabled" in poly.ids[name], name
    assert len(poly.scripts) == 1
    scripts = "\n".join(poly.scripts)
    assert "/api/polymarket/live" in scripts
    assert "/api/manual-trade" not in scripts
    assert "/api/autotrader" not in scripts
    assert "/api/live" not in scripts
    assert 'href="/polymarket/api"' in html
    assert 'href="/polymarket"' in render_polymarket_api_page()


def test_polymarket_navigation_only_trade_history_api():
    import re
    from kalshi_edge.bootstrap.polymarket_ui import render_polymarket_history_page
    pages = (render_polymarket_page(), render_polymarket_history_page(), render_polymarket_api_page())
    routes = ("/polymarket", "/polymarket/history", "/polymarket/api")
    for page, active in zip(pages, routes):
        nav = re.search(r'<nav class="site-nav"[^>]*>(.*?)</nav>', page, re.S).group(1)
        assert re.findall(r'href="([^"]+)"', nav) == list(routes)
        assert 'aria-disabled' not in nav
        assert nav.count('aria-current="page"') == 1
        assert f'aria-current="page" href="{active}"' in nav
    history = Page(pages[1])
    assert all(key in history.ids for key in ("accuracy", "correctness", "history-rows"))
    assert not history.scripts
    assert "No Polymarket forecasts have been recorded" in pages[1]
