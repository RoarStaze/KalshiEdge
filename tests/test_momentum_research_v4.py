import numpy as np
import pytest

from kalshi_edge.bootstrap.momentum_research_v4 import (
    joint_labels, marginals, policy_metrics, match_threshold, temperature_scale,
)

def test_joint_target_retains_both_events():
    y=np.array([[0,0],[0,1],[1,0],[1,1]])
    assert joint_labels(y).tolist()==[0,1,2,3]
    clean,continuation,adverse=marginals(np.array([[.1,.2,.3,.4]]))
    assert clean[0]==pytest.approx(.3)
    assert continuation[0]==pytest.approx(.7)
    assert adverse[0]==pytest.approx(.6)

def test_calibration_preserves_joint_distribution():
    p=np.array([[.1,.2,.3,.4],[.8,.1,.05,.05]])
    result=temperature_scale(p,2)
    assert np.allclose(result.sum(axis=1),1)
    assert np.all(result>0)
    assert result[1,0]<p[1,0]

def test_threshold_matches_calibration_not_holdout():
    scores=np.array([.1,.2,.3,.4,.5])
    allowed=np.array([True,False,True,True,True])
    threshold=match_threshold(scores,allowed,2)
    assert ((scores>threshold)&allowed).sum()==2
    assert match_threshold(scores,allowed,0)==1.0
    assert match_threshold(np.array([.5,.5,.5]),np.ones(3,dtype=bool),1)==.5

def test_clean_continuation_is_not_merely_continuation():
    y=np.array([[1,0],[1,1],[0,0],[0,1]])
    r=policy_metrics(y,np.array([True,True,False,False]),np.array([False,True,False,True]))
    assert r["continuation_precision"]==1
    assert r["clean_precision"]==.5
    assert r["base_clean_rate"]==.25
    assert r["adverse_rate_when_confirmed"]==.5
