from kalshi_edge.bootstrap.momentum_research_v3 import features, market_folds, score_policy
from test_joint_momentum_v2 import prepared
from test_joint_momentum import NOW, NS, TICKER

def test_features_are_causal_and_side_normalized():
    rows=prepared()
    a=features(rows,15,1)
    assert a is not None
    rows[-1]["kalshi_yes_ask"]=.99
    assert features(rows,15,1)==a
    down=features(prepared(side=-1),15,-1)
    assert abs(a["mid_5"]-down["mid_5"])<1e-9
    assert a["flow"]==down["flow"]

def test_no_join_across_epoch():
    rows=prepared()
    rows[14]["market_stream_epoch"]=2
    assert features(rows,15,1) is None

def test_chronological_market_folds():
    markets=[(str(i),i*100,i*100+50) for i in range(100)]
    folds=market_folds(markets)
    assert len(folds)==3
    seen=set()
    for train,cal,test in folds:
        assert max(map(int,train))<min(map(int,cal))
        assert max(map(int,cal))<min(map(int,test))
        assert not seen.intersection(test)
        seen.update(test)

def test_metrics_expose_base_rate_and_abstention():
    result=score_policy([1,0,1,0],[0,1,1,0],[True,False,False,False],[False,True,False,False])
    assert result["base_continuation_rate"]==.5
    assert result["base_adverse_rate"]==.5
    assert result["confirmation_coverage"]==.25
    assert result["continuation_precision"]==1
    assert result["high_risk_adverse_rate"]==1
