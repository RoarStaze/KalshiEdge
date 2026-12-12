import numpy as np
import pytest

from kalshi_edge.bootstrap.xgb_v21 import (
    NS, STEP, synchronized_reference, fit_reference, reference_adjustments,
    correction_matrix, benchmark,
)


def test_synchronized_basis_and_no_future_data():
    t=np.arange(1,10,dtype=np.int64)*STEP
    cb=np.full((9,5),100.)
    bs=np.full((9,5),101.)
    st=np.arange(1,46,dtype=np.int64)*60*NS
    spot=np.full((45,7),99.)
    cutoff=5*STEP+420*NS
    a=synchronized_reference((t,cb),(t,bs),(st,spot),cutoff,100.)
    assert a[4]==1.
    assert a[0]==0.
    assert a[1]==pytest.approx(np.log(1.01)*10000)
    assert a[2]==pytest.approx(np.log(100/99)*10000)
    assert a[3]==pytest.approx(np.log(101/99)*10000)
    cb[t>=cutoff,:]=999.
    spot[st>=cutoff,:]=999.
    assert np.array_equal(a,synchronized_reference((t,cb),(t,bs),(st,spot),cutoff,100.))
    # The USD and spot basis must use the exact same completion timestamp.
    keep=st!=6*STEP
    assert synchronized_reference((t,cb),(t,bs),(st[keep],spot[keep]),cutoff,100.)[4]==0.


def test_fit_weights_are_convex_and_exclude_future_rows():
    n=400
    a=np.zeros((n,5))
    a[:,0]=np.linspace(-6,6,n)
    a[:,1]=0.
    a[:,2]=2.
    a[:,3]=3.
    a[:,4]=1.
    vol=np.linspace(.1,1.,n)
    stage=fit_reference(a[:300],vol[:300])
    assert stage["global"]["coinbase_weight"]==0.
    assert stage["global"]["bitstamp_weight"]==1.
    q=reference_adjustments(stage,a,vol)
    assert np.allclose(q["global"],3.)
    a[300:,:4]=500.
    other=fit_reference(a[:300],vol[:300])
    assert other==stage
    for k in ("low","high"):
        assert 0<=stage[k]["coinbase_weight"]<=1
        assert stage[k]["coinbase_weight"]+stage[k]["bitstamp_weight"]==pytest.approx(1.)


def test_missing_reference_is_neutral_and_bounds_apply():
    a=np.tile([2.,-2.,100.,100.,1.],(400,1))
    vol=np.ones(400)
    stage=fit_reference(a,vol)
    a[-1,4]=0.
    q=reference_adjustments(stage,a,vol)
    for v in q.values():
        assert v[-1]==0 and np.max(np.abs(v))<=25
    features=correction_matrix(np.zeros(400),np.ones(400),q["global"],a[:,4])
    assert np.isfinite(features).all()
    assert np.array_equal(features[-1],np.zeros(features.shape[1]))


def test_paired_walk_forward():
    rng=np.random.default_rng(21)
    n=600
    z=rng.normal(size=n)
    x=np.column_stack((z,rng.normal(size=n)))
    raw=z*10
    scale=np.full(n,10.)
    a=np.column_stack((rng.normal(size=(n,4)),np.ones(n)))
    y=(z+rng.normal(size=n)>0).astype(int)
    result=benchmark(x,y,(0,1),raw,scale,a,rounds=8,threads=1,device="cpu")
    assert result["evaluated_markets"]==180
    assert not result["promotion_allowed"]
    assert set(result["pooled"])=={"incumbent_refit","snapshot_xgb","equal_residual",
        "global_residual","regime_residual","anchored_residual","reference_structural","tuned"}
    assert result["matched_coverage"]["global_residual"]["0.40"]["selected"]==72
