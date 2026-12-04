from kalshi_edge.bootstrap.momentum_research_v5 import matched_cohort, readiness

def test_matched_cohort_preserves_order_and_labels():
    examples=[("A",1,{"side":1},(True,False),{},{}),
              ("B",2,{"side":-1},(False,True),{},{}),
              ("C",3,{"side":1},(False,False),{},{})]
    bounds=[("A",0,1),("B",2,3),("C",4,5)]
    selected,extended,b=matched_cohort(examples,bounds,{2:{"depth_x":3},0:{"depth_x":1}})
    assert selected==[examples[0],examples[2]]
    assert extended==[{"side":1,"depth_x":1},{"side":1,"depth_x":3}]
    assert b==[bounds[0],bounds[2]]
    assert "depth_x" not in examples[0][2]

def test_insufficient_capture_blocks_fit():
    assert readiness(59,5000)=="INSUFFICIENT_CAPTURE_MARKETS"
    assert readiness(60,299)=="INSUFFICIENT_CAPTURE_ROWS"
    assert readiness(60,300)=="READY"
