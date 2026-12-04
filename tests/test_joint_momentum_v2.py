from kalshi_edge.bootstrap.joint_momentum_v2 import assess_joint_momentum_v2
from test_joint_momentum import rows, NOW, NS, TICKER

def prepared(**kwargs):
    r=rows(**kwargs)
    for x in r:
        x["feed_quality"]["kalshi_stale_seconds"]=0.1
    return r

def run(r):
    return assess_joint_momentum_v2(r, now_ns=NOW, market_ticker=TICKER)

def test_clean_trend():
    for side in (1,-1):
        x=run(prepared(side=side))
        assert x["momentum"]=="CONFIRMED" and x["risk"]=="LOW"

def test_stale_underlying_book_rejected_even_with_fresh_model():
    r=prepared()
    r[-1]["feed_quality"]["kalshi_stale_seconds"]=4
    assert run(r)["risk"]=="UNAVAILABLE"

def test_pullback_vetoes_positive_endpoint():
    r=prepared()
    for i in (27,28):
        r[i]["kalshi_yes_bid"]+=.035
        r[i]["kalshi_yes_ask"]+=.035
    x=run(r)
    assert x["risk"]=="HIGH" and x["momentum"]!="CONFIRMED"

def test_pressure_turn_vetoes_confirmation():
    r=prepared()
    for x in r[-3:]:
        x["kalshi_taker_signed_volume_10s"]=-40
        x["kalshi_yes_bid_depth"]=20
        x["kalshi_yes_ask_depth"]=80
    assert run(r)["risk"]=="HIGH"

def test_early_signal_is_not_confirmation():
    x=run(prepared()[-8:])
    assert x["momentum"]!="CONFIRMED"
    assert x["observed_ts_ns"]==NOW

def test_one_sample_quote_spike_not_confirmation():
    r=prepared(flat=True)
    r[-1]["kalshi_yes_bid"]+=.03
    r[-1]["kalshi_yes_ask"]+=.03
    assert run(r)["momentum"]!="CONFIRMED"

def test_missing_quote_age_fails_closed():
    assert run(rows())["risk"]=="UNAVAILABLE"
