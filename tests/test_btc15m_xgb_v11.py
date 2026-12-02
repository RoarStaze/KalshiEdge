import numpy as np
import pytest
from kalshi_edge.bootstrap.types import FeatureRow
from kalshi_edge.bootstrap.xgb_v11 import CHECKPOINTS, assemble_sequences, normalize, run_experiment


def rows():
    return [FeatureRow(market_ticker=f"KXBTC15M-{i}",split_group_id=f"g{i}",
        checkpoint_ts_ns=(i+2)*900_000_000_000-s*1_000_000_000,
        label_yes=i%2,features={"seconds_remaining":float(s),"value":float(s+i)},
        source_max_ts_ns={"btc":(i+2)*900_000_000_000-s*1_000_000_000})
        for i in range(3) for s in CHECKPOINTS]


def test_exact_sequence_order_and_missing_rejection():
    data=rows()
    x,final=assemble_sequences(reversed(data),["seconds_remaining","value"])
    assert x.shape==(3,7,2)
    assert np.array_equal(x[0,:,0],CHECKPOINTS)
    assert [r.market_ticker for r in final]==["KXBTC15M-0","KXBTC15M-1","KXBTC15M-2"]
    with pytest.raises(ValueError):
        assemble_sequences(data[1:],["seconds_remaining","value"])


def test_future_and_inconsistent_identity_rejected():
    data=rows()
    with pytest.raises(ValueError):
        assemble_sequences(data+[data[0]],["seconds_remaining","value"])
    with pytest.raises(ValueError):
        assemble_sequences([data[0].model_copy(update={"source_max_ts_ns":{"btc":10**20}}),*data[1:]],["seconds_remaining","value"])
    with pytest.raises(ValueError):
        assemble_sequences([data[0].model_copy(update={"checkpoint_ts_ns":data[0].checkpoint_ts_ns+1}),*data[1:]],["seconds_remaining","value"])


def test_normalization_uses_fit_only():
    x=np.arange(42,dtype=float).reshape(3,7,2)
    a,mean,scale=normalize(x,np.array([0,1]))
    b=x.copy()
    b[2]+=100000
    _,m,s=normalize(b,np.array([0,1]))
    assert np.array_equal(mean,m)
    assert np.array_equal(scale,s)
    assert np.isfinite(a).all()


def test_neural_architectures_walk_forward():
    pytest.importorskip("torch")
    rng=np.random.default_rng(11)
    x=rng.normal(size=(600,7,3))
    y=(x[:,0,0]+x[:,-1,0]>0).astype(int)
    result=run_experiment(x,y,epochs=1,threads=1,device="cpu",batch_size=128)
    assert result["evaluated_markets"]==180
    assert result["promotion_allowed"] is False
    assert set(result["pooled"])=={"binary_xgb","flattened_xgb","snapshot_gru","gru","tcn","attention"}
    assert result["matched_coverage"]["gru"]["0.40"]["selected"]==72
    assert len(result["folds"])==3
