from kalshi_edge.bootstrap.momentum_archive import (
    snapshot, examples_for_market, NS, DAY_START, INCIDENT_START, INCIDENT_END,
)

def raw(b=.59,a=.61):
    r={}
    for side,price,step in (("bid",b,-.01),("ask",a,.01)):
        for i in range(10):
            r[f"{side}_px_{i}"]=price+i*step
            r[f"{side}_sz_{i}"]=10+i
    return r

def fixture():
    start=DAY_START+3600*NS
    rows=[(start+i*NS,snapshot(raw(.59+i*.001,.61+i*.001))) for i in range(90)]
    return rows,start,start+90*NS

def test_snapshot_uses_yes_ask_coordinates():
    b,a=snapshot(raw())
    assert b[0]==(.59,10.)
    assert a[0]==(.61,10.)

def test_reject_crossed_or_missing_best():
    assert snapshot(raw(.62,.61)) is None
    r=raw()
    r["bid_px_0"]=None
    assert snapshot(r) is None

def test_causal_features_and_future_label():
    rows,opened,closed=fixture()
    ex=examples_for_market(rows,opened,closed)
    assert ex
    t,base,depth,label=ex[0]
    assert label==(True,False)
    assert depth["bid_top3"]==33
    changed=[(ts,snapshot(raw(.40,.42)) if ts>t else book) for ts,book in rows]
    other=examples_for_market(changed,opened,closed)
    assert other[0][1:3]==ex[0][1:3]
    assert other[0][3]!=label

def test_gaps_and_incident_are_not_filled():
    rows,opened,closed=fixture()
    assert not examples_for_market(rows[::2],opened,closed)
    shifted=[(INCIDENT_START+(ts-opened),book) for ts,book in rows]
    assert not examples_for_market(shifted,INCIDENT_START,INCIDENT_END)

def test_duplicate_timestamp_rejected():
    rows,opened,closed=fixture()
    assert not examples_for_market(rows+[rows[0]],opened,closed)
