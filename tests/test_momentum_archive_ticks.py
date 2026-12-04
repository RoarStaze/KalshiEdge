from kalshi_edge.bootstrap.momentum_archive_ticks import event_features, join_examples, NS
from kalshi_edge.bootstrap.momentum_archive import examples_for_market
from test_momentum_archive import fixture


def bars():
    # yes-add, yes-remove, no-add, no-remove, delta count, snapshot count, invalid count
    book={i:(10.,2.,3.,5.,4,0,0) for i in range(70,101)}
    # yes volume, no volume, yes count, no count, backfill count, invalid count
    trades={i:(8.,2.,3,1,0,0) for i in range(70,101)}
    return book,trades


def test_receipt_time_and_side_orientation():
    book,trades=bars()
    f=event_features(book,trades,100*NS,1)
    assert f["event_bid_add_5"]==50
    assert f["event_ask_remove_5"]==25
    assert f["event_trade_net_5"]==30
    book[100]=(100000.,0.,0.,0.,1,0,0)
    assert event_features(book,trades,100*NS,1)==f
    down=event_features(book,trades,100*NS,-1)
    assert down["event_bid_add_5"]==15
    assert down["event_trade_net_5"]==-30
    assert down["event_delta_imbalance_5"]==-f["event_delta_imbalance_5"]


def test_resets_gaps_and_invalid_windows_reject():
    book,trades=bars()
    book[99]=(10.,2.,3.,5.,4,1,0)
    assert event_features(book,trades,100*NS,1) is None
    book,trades=bars()
    del book[71]
    assert event_features(book,trades,100*NS,1) is None
    book,trades=bars()
    trades[98]=(8.,2.,3,1,0,1)
    assert event_features(book,trades,100*NS,1) is None


def test_join_keeps_snapshot_baseline_unchanged():
    book,trades=bars()
    e=("A",100*NS,{"side":1},{"imbalance":.4},(True,False))
    cohort,features,bounds=join_examples([e],[("A",0,200*NS)],{"A":book},{"A":trades})
    assert cohort==[e]
    assert features[0]["event_trade_net_5"]==30
    assert bounds==[("A",0,200*NS)]
    assert e[3]=={"imbalance":.4}


def test_horizon_spacing_and_future_window():
    rows,opened,closed=fixture()
    ex=examples_for_market(rows,opened,closed,horizon=30)
    assert ex and ex[0][3]==(True,False)
    assert all(b[0]-a[0]>=35*NS for a,b in zip(ex,ex[1:]))
    assert not examples_for_market(rows,opened,closed,horizon=60)
