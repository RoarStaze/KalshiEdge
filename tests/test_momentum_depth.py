import json
from pathlib import Path

from kalshi_edge.bootstrap.momentum_depth import scan_captures

NS=10**9
T="KXBTC15M-TEST"

def capture(tmp_path, *, gap=False, complete=True, duplicate=False):
    root=tmp_path/"momentum"/"kalshi"
    root.mkdir(parents=True)
    rows=[]
    def add(kind,t,payload):
        rows.append(dict(schema=1,venue="kalshi",ticker=T,segment="segment1",
                         ordinal=len(rows),kind=kind,receive_ts_ns=t*NS,payload=payload))
    def book(kind,t,seq,msg):
        add(kind,t,dict(sid=1,seq=seq,msg=dict(market_ticker=T,**msg)))
    add("start",1,dict(book_price_convention="yes",open_ts_ns=NS,close_ts_ns=100*NS))
    book("orderbook_snapshot",2,1,dict(yes_dollars_fp=[[".59","100"],[".58","50"]],
        no_dollars_fp=[[".61","20"],[".62","30"]]))
    book("orderbook_delta",32,3 if gap else 2,dict(side="no",price_dollars=".61",delta_fp="-5"))
    add("trade",33,dict(msg=dict(market_ticker=T,trade_id="a",taker_side="yes",count_fp="10")))
    book("orderbook_delta",34,4 if gap else 3,dict(side="yes",price_dollars=".59",delta_fp="10"))
    # This future update must not affect the sample at 35s.
    book("orderbook_delta",36,5 if gap else 4,dict(side="yes",price_dollars=".59",delta_fp="500"))
    if complete:
        add("end",40,{})
    (root/"a.jsonl").write_text("\n".join(json.dumps(r) for r in rows)+"\n")
    if duplicate:
        (root/"b.jsonl").write_text((root/"a.jsonl").read_text().replace("segment1","segment2"))
    return [(T,35*NS,{"side":1,"mid":.60,"spread":.02,"quote_age":1.},(True,False),{}, {})]

def test_depth_and_flow_are_causal(tmp_path):
    examples=capture(tmp_path)
    matched,audit=scan_captures(tmp_path,examples)
    assert audit["matched_rows"]==1
    f=matched[0]
    assert f["depth_bid_top3"]==160
    assert f["depth_ask_top3"]==45
    assert f["depth_ask_remove_5"]==5
    assert f["depth_bid_add_5"]==10
    assert f["depth_trade_net_5"]==10
    assert f["depth_microprice_edge"]>0

def test_down_side_normalization(tmp_path):
    examples=capture(tmp_path)
    examples[0][2].update(side=-1,mid=.40)
    matched,_=scan_captures(tmp_path,examples)
    assert matched[0]["depth_bid_top3"]==45
    assert matched[0]["depth_ask_top3"]==160
    assert matched[0]["depth_trade_net_5"]==-10

def test_sequence_gap_rejects_whole_segment(tmp_path):
    matched,audit=scan_captures(tmp_path,capture(tmp_path,gap=True))
    assert not matched
    assert audit["invalid_segments"]==1

def test_incomplete_and_duplicate_rejected(tmp_path):
    a=tmp_path/"a"; b=tmp_path/"b"
    assert not scan_captures(a,capture(a,complete=False))[0]
    matched,audit=scan_captures(b,capture(b,duplicate=True))
    assert not matched
    assert audit["ambiguous_rows"]==1

def test_snapshot_mismatch_rejected(tmp_path):
    examples=capture(tmp_path)
    examples[0][2]["mid"]=.62
    assert not scan_captures(tmp_path,examples)[0]
