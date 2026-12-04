import math
from kalshi_edge.bootstrap.polymarket_forecast import matching_champion, reference_samples, supported_rules
from kalshi_edge.bootstrap import polymarket_us as p

NOW=1800000420
MARKET={"end":1800000900,"strike":60000.0,"index_symbol":"BRTI","rules":"CF Benchmarks BRTI: 60 BRTI prices collected in the last minute and averaged; rounded to the nearest 2 decimal places; greater than or equal to the price to beat."}
LIVE={"status":"LIVE","market_close_ts_ns":MARKET["end"]*10**9,"strike":60000.0,
      "market_ticker":"KXBTC15M-TEST","latest_prediction":{"status":"OK","prediction_ts_ns":NOW*10**9,"p_yes":.81,"model_hash":"a"*64,"feed_quality":{"healthy":True}}}

def test_transfer_requires_exact_strike_close_and_freshness():
    assert matching_champion(MARKET,LIVE,NOW)["p_up"] == .81
    assert matching_champion({**MARKET,"strike":60000.01},LIVE,NOW) is None
    assert matching_champion({**MARKET,"end":MARKET["end"]+1},LIVE,NOW) is None
    assert matching_champion(MARKET,LIVE,NOW+10) is None
    assert matching_champion({**MARKET,"index_symbol":"CHAINLINK"},LIVE,NOW) is None

def test_samples_do_not_use_gap_fill_or_future():
    payload={"series":[{"asset":p.ASSET,"currency":"USD","bucket":p.BUCKET,"candles":[
        {"timestamp":str(NOW-2),"tickCount":"1","close":"60001"},
        {"timestamp":NOW-1,"tickCount":0,"close":"60002"},
        {"timestamp":NOW,"tickCount":1,"close":"60003"}]}]}
    assert reference_samples(payload,NOW)=={NOW-2:60001.0}
    assert p.parse_reference(payload,NOW)==(60001.0,NOW-1)


def test_multi_tick_reference_is_usable_for_live_research_not_exact_settlement():
    payload={"series":[{"asset":p.ASSET,"currency":"USD","bucket":p.BUCKET,"candles":[
        {"timestamp":NOW-3,"tickCount":1,"close":"60000"},
        {"timestamp":NOW-2,"tickCount":3,"close":"60001"},
        {"timestamp":NOW-1,"tickCount":0,"close":"60002"}]}]}
    assert reference_samples(payload,NOW)=={NOW-3:60000.,NOW-2:60001.}
    assert reference_samples(payload,NOW,exact=True)=={NOW-3:60000.}
    assert p.parse_reference(payload,NOW)==(60001.,NOW-1)


def test_duplicate_reference_buckets_rejected():
    payload={"series":[{"asset":p.ASSET,"currency":"USD","bucket":p.BUCKET,"candles":[
        {"timestamp":NOW-2,"tickCount":2,"close":"60001"},
        {"timestamp":NOW-2,"tickCount":1,"close":"60002"}]}]}
    assert reference_samples(payload,NOW)=={}
    assert reference_samples(payload,NOW,exact=True)=={}
