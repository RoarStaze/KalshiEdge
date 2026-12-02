import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v6 import (
    folds, fit_weight, select_threshold, run_experiment,
)


def test_folds_are_chronological_and_disjoint():
    fs=folds(600)
    assert len(fs)==3
    assert sum(len(v) for _,_,v in fs)==300
    for fit,cal,val in fs:
        assert fit[-1]+4<cal[0]
        assert cal[-1]+4<val[0]
    assert len(set(np.concatenate([v for _,_,v in fs])))==300


def test_weight_prefers_better_model():
    y=np.tile([0,1],100)
    p=np.where(y,.9,.1)
    q=np.full(len(y),.5)
    assert fit_weight(y,p,q)==1.
    assert fit_weight(y,q,p)==0.


def test_threshold_frozen_from_calibration():
    p=np.array([.99,.98,.97,.96,.95,.94,.93,.92,.91,.90])
    threshold=select_threshold(p,np.ones(len(p),dtype=bool),.4)
    assert np.sum(p>=threshold)==4
    assert select_threshold(p,np.zeros(len(p),dtype=bool),.4) is None


def test_full_benchmark_reports_paired_metrics_and_fixed_gates():
    rng=np.random.default_rng(18)
    y=rng.integers(0,2,600)
    p=np.clip(.25+.5*y+rng.normal(0,.2,len(y)),.01,.99)
    q=np.clip(.25+.5*y+rng.normal(0,.2,len(y)),.01,.99)
    result=run_experiment(y,p,q,np.arange(600)*900_000_000_000+1,
                          bid=np.full(600,.4),ask=np.full(600,.6),
                          incumbent_issued=np.ones(600,dtype=bool))
    assert result["promotion_allowed"] is False
    assert result["evaluated_markets"]==300
    assert result["pooled"]["equal_blend"]["n"]==300
    assert result["matched_coverage"]["fitted_blend"]["0.40"]["selected"]==120
    assert result["frozen_coverage_policy"]["agreement_blend"]["qualified"]<=300
    assert result["quote_proxy"]["incumbent_actual"]["priced"]==300
    assert result["quote_proxy"]["incumbent_actual"]["executable_returns_verified"] is False
    assert result["disagreement"]["same_direction"]["n"]+result["disagreement"]["opposite_direction"]["n"]==300


def test_rejects_duplicate_time_and_small_samples():
    y=np.tile([0,1],200)
    with pytest.raises(ValueError):
        run_experiment(y,np.full(400,.5),np.full(400,.5),np.ones(400))
    with pytest.raises(ValueError):
        folds(100)
