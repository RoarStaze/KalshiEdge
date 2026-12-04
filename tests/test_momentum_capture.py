import json
from types import SimpleNamespace

from kalshi_edge.bootstrap.momentum_capture import MomentumRecorder


def market():
    return SimpleNamespace(ticker="KXBTC15M-TEST", strike=60000., open_ts_ns=100,
                           close_ts_ns=900000000100)


def test_full_book_trade_and_brti_are_recorded_without_private_fields(tmp_path):
    recorder=MomentumRecorder(tmp_path, min_free_bytes=0)
    recorder.begin(market())
    recorder.frame({"type":"orderbook_snapshot","sid":1,"seq":2,"msg":{
        "market_ticker":"KXBTC15M-TEST","yes_dollars_fp":[[".52","4"],[".51","8"]],
        "no_dollars_fp":[[".54","3"]],"private_key":"never"}}, (), 200)
    recorder.frame({"type":"orderbook_delta","sid":1,"seq":3,"msg":{
        "market_ticker":"KXBTC15M-TEST","side":"yes","price_dollars":".51",
        "delta_fp":"-2","client_order_id":"never"}}, (), 300)
    recorder.frame({"type":"trade","msg":{"market_ticker":"KXBTC15M-TEST",
        "yes_price_dollars":".52","count_fp":"2","taker_side":"yes","trade_id":"public"}}, (), 400)
    recorder.frame({"type":"cfbenchmarks_value","msg":{"index_id":"BRTI"}},
        (SimpleNamespace(source_ts_ns=350,value=60001.,trailing_average=None),),500)
    recorder.end();recorder.close()
    rows=[json.loads(line) for line in recorder.path.read_text().splitlines()]
    assert [r["kind"] for r in rows]==["start","orderbook_snapshot","orderbook_delta","trade","brti","end"]
    assert [r["ordinal"] for r in rows]==list(range(6))
    assert len({r["segment"] for r in rows})==1
    assert rows[1]["payload"]["msg"]["yes_dollars_fp"][1]==[".51","8"]
    assert rows[2]["payload"]["msg"]["delta_fp"]=="-2"
    assert rows[4]["receive_ts_ns"]==500 and rows[4]["payload"]["source_ts_ns"]==350
    assert "never" not in recorder.path.read_text()


def test_reconnect_and_wrong_market(tmp_path):
    recorder=MomentumRecorder(tmp_path, min_free_bytes=0)
    recorder.begin(market())
    recorder.frame({"type":"trade","msg":{"market_ticker":"OTHER"}},(),200)
    recorder.end()
    recorder.begin(market());recorder.end();recorder.close()
    rows=[json.loads(line) for line in recorder.path.read_text().splitlines()]
    assert [r["ordinal"] for r in rows]==[0,1,0,1]
    assert rows[0]["segment"]!=rows[2]["segment"]


def test_disk_limit_disables_without_raising(tmp_path):
    recorder=MomentumRecorder(tmp_path, min_free_bytes=10**30)
    recorder.begin(market());recorder.end();recorder.close()
    assert recorder.disabled
