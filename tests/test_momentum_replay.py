from kalshi_edge.bootstrap.momentum_replay import forward_label
from test_joint_momentum_v2 import prepared
from test_joint_momentum import NS

def test_label_requires_same_stream_and_horizon():
    rows=prepared()
    assert forward_label(rows,0,1,15)==(True,False)
    assert forward_label(rows,0,-1,15)==(False,False)
    assert forward_label(rows,25,1,15) is None
    rows[7]["market_stream_epoch"]=2
    assert forward_label(rows,0,1,15) is None

def test_adverse_excursion_detects_recovery():
    rows=prepared()
    rows[4]["kalshi_yes_bid"]-=.03
    rows[4]["kalshi_yes_ask"]-=.03
    assert forward_label(rows,0,1,15)==(True,True)
