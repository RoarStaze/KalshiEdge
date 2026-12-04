import math
import pytest
from kalshi_edge.bootstrap.cheap_reversal_model import features, fit_candidate, score_candidate

NS=10**9

def row(i, outcome=False):
    close=(1000+900*i)*NS
    return {'market_ticker':f'KXBTC15M-TEST-{i}', 'prediction_ts_ns':close-240*NS,
            'seconds_remaining':240, 'status':'OK', 'feed_quality':{'healthy':True},
            'p_yes':.3 if outcome else .07, 'p_no':.7 if outcome else .93,
            'kalshi_yes_bid':.05,'kalshi_yes_ask':.06, 'model_hash':'base-test',
            'strike':100_000, 'brti_value':99_900, 'brti_source_ts_ns':close-240*NS}

def test_features_causal_and_missing_safe():
    r=row(1); a=features(r)
    assert a is not None and all(math.isfinite(v) for v in a)
    r['brti_source_ts_ns']=r['prediction_ts_ns']+NS
    assert features(r)!=a
    r['kalshi_yes_ask']=None
    assert features(r) is None

def test_fit_groups_and_protects_reserved_markets():
    samples=[]
    for i in range(150):
        r=row(i,i%3==0); close=r['prediction_ts_ns']+240*NS
        samples.append((r,close,i%3==0))
        samples.append((r,close,i%3==0))
    reserved=lambda close: close<=samples[19][1]
    artifact=fit_candidate(samples, reserved=reserved)
    assert artifact['status']=='DEVELOPMENT_ONLY'
    assert sum(artifact['market_counts'].values())==140
    assert artifact['development_metrics']['brier']>=0
    test=row(151)
    assert 0<=score_candidate(artifact,test)<=1
    test['model_hash']='changed'
    assert score_candidate(artifact,test) is None
    assert score_candidate(artifact,row(0)) is None

def test_too_few_markets_blocks_fit():
    r=row(1)
    with pytest.raises(ValueError,match='market'):
        fit_candidate([(r,r['prediction_ts_ns']+240*NS,True)],reserved=lambda close:False)
