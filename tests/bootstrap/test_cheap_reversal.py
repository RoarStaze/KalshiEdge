from kalshi_edge.bootstrap.cheap_reversal import inspect_cheap_side

NS = 10**9
TICKER = 'KXBTC15M-TEST'


def snapshot(**overrides):
    return dict(market_ticker=TICKER, prediction_ts_ns=100*NS,
                status='OK', feed_quality={'healthy': True}, seconds_remaining=240,
                p_yes=.21, p_no=.79, kalshi_yes_bid=.04, kalshi_yes_ask=.05,
                kalshi_yes_ask_depth=5, kalshi_yes_bid_depth=10, **overrides)


def check(row, now=100*NS, ticker=TICKER):
    return inspect_cheap_side(row, now_ns=now, market_ticker=ticker)


def test_cheap_yes():
    result=check(snapshot())
    assert result['status']=='CANDIDATE'
    assert result['side']=='UP'
    assert result['quoted_ask']==.05
    assert result['standard_probability']==.21
    assert result['gross_edge']==.16
    assert result['reversal_probability'] is None
    assert not result['live_orders_enabled']


def test_cheap_no_uses_complement_of_yes_bid():
    row=snapshot(); row.update(p_yes=.76,p_no=.24,kalshi_yes_bid=.95,kalshi_yes_ask=.96)
    result=check(row)
    assert result['side']=='DOWN'
    assert result['quoted_ask']==.05
    assert result['standard_probability']==.24


def test_missing_book_preserves_probability_but_no_candidate():
    row=snapshot(); row.update(kalshi_yes_bid=None,kalshi_yes_ask=None)
    result=check(row)
    assert result['status']=='NO_QUOTE'
    assert result['standard_p_yes']==.21
    assert result['side'] is None
    assert result['gross_edge'] is None


def test_no_cheap_side_or_stale_data():
    row=snapshot();row.update(kalshi_yes_bid=.45,kalshi_yes_ask=.46)
    assert check(row)['status']=='NO_CHEAP_SIDE'
    assert check(snapshot(),now=106*NS)['status']=='UNAVAILABLE'
    assert check(snapshot(),ticker='KXBTC15M-OTHER')['status']=='UNAVAILABLE'
    assert check(snapshot(),now=99*NS)['status']=='UNAVAILABLE'


def test_no_liquidity_is_not_a_fill_or_buy_signal():
    row=snapshot();row.update(kalshi_yes_ask_depth=0)
    result=check(row)
    assert result['status']=='CANDIDATE'
    assert result['quote_depth']==0
    assert result['live_orders_enabled'] is False
    assert result['reversal_probability'] is None


def test_crossed_book_or_inconsistent_probability_fails_closed():
    row=snapshot();row.update(kalshi_yes_bid=.07)
    assert check(row)['status']=='NO_QUOTE'
    row=snapshot();row.update(p_no=.20)
    assert check(row)['status']=='UNAVAILABLE'
