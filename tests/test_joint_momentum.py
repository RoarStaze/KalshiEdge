from kalshi_edge.bootstrap.joint_momentum import assess_joint_momentum

NS=10**9
NOW=1800000000*NS
TICKER="KXBTC15M-TEST"

def rows(side=1, *, widen=False, adverse=False, flat=False):
    out=[]
    for i in range(31):
        move=0 if flat else i*.001*side
        mid=.60+move if side==1 else .40+move
        spread=.02 if not widen else .02+i*.002
        flow=-side if adverse else side
        out.append(dict(market_ticker=TICKER,market_stream_epoch=1,status="OK",
            feed_quality={"healthy":True},prediction_ts_ns=NOW-(30-i)*NS,
            kalshi_yes_bid=mid-spread/2,kalshi_yes_ask=mid+spread/2,
            p_yes=.60+i*.001*flow if side==1 else .40+i*.001*flow,
            strike=60000,brti_value=60000+i*flow,brti_source_ts_ns=NOW-(30-i)*NS,
            kalshi_yes_bid_depth=80 if flow==1 else 20,kalshi_yes_ask_depth=20 if flow==1 else 80,
            kalshi_taker_signed_volume_10s=flow*40,kalshi_taker_total_volume_10s=50))
    return out

def run(data,now=NOW):
    return assess_joint_momentum(data,now_ns=now,market_ticker=TICKER)

def test_aligned_both_directions():
    for side,direction in [(1,"UP"),(-1,"DOWN")]:
        result=run(rows(side))
        assert result["direction"]==direction
        assert result["momentum"]=="CONFIRMED"
        assert result["risk"]=="LOW"

def test_conflict_cannot_be_confirmed():
    result=run(rows(adverse=True))
    assert result["momentum"]=="CONFLICT"
    assert result["risk"]=="HIGH"

def test_wide_spread_and_flat_cannot_confirm():
    assert run(rows(widen=True))["momentum"]!="CONFIRMED"
    assert run(rows(flat=True))["momentum"]!="CONFIRMED"

def test_stale_gap_and_reconnect():
    assert run(rows(),NOW+4*NS)["risk"]=="UNAVAILABLE"
    r=rows()
    r[-1]["market_stream_epoch"]=2
    assert run(r)["risk"]=="UNAVAILABLE"
    r=rows()
    assert run(r[:15]+r[-3:])["risk"]=="UNAVAILABLE"

def test_no_eligible_side_and_missing_evidence():
    r=rows()
    for row in r:
        row.update(kalshi_yes_bid=.49,kalshi_yes_ask=.51)
    assert run(r)["momentum"]=="MONITORING"
    r=rows()
    for row in r:
        for key in ("brti_value","kalshi_yes_bid_depth","kalshi_taker_total_volume_10s"):
            row.pop(key)
    assert run(r)["momentum"]!="CONFIRMED"
