import json
from datetime import datetime, timezone
from kalshi_edge.weather.hourly_score_cache import CachedScorer


def test_exact_inputs_and_model_revision_invalidate_cache(tmp_path):
    calls=[]
    def scorer(pairs, **kw):
        calls.append(1)
        return {'score':pairs[0][0]['p'],'rows':[1,2]}
    pairs=[({'p':.5},{})]
    kw=dict(city='chicago',lead=30,pool=[('chicago',30,*pairs[0])],boundaries=(datetime(2026,11,1,tzinfo=timezone.utc),),audit=True)
    log=[]
    cache=CachedScorer(tmp_path,'v1',scorer,progress=log.append)
    assert cache(pairs,**kw)==cache(pairs,**kw)
    assert len(calls)==1 and 'HIT' in log[-1]
    cache(pairs,**dict(kw,pool=[]))
    cache([({'p':.6},{})],**kw)
    CachedScorer(tmp_path,'v2',scorer)(pairs,**kw)
    assert len(calls)==4


def test_corrupt_cache_recomputes_and_interrupted_fit_not_saved(tmp_path):
    calls=[]
    def scorer(pairs, **kw):
        calls.append(1)
        if len(calls)==2:raise RuntimeError('interrupted')
        return {'result':len(calls)}
    cache=CachedScorer(tmp_path,'v1',scorer)
    assert cache([])=={'result':1}
    path=next(tmp_path.glob('*.json'))
    data=json.loads(path.read_text());data['result']['result']=999;path.write_text(json.dumps(data))
    import pytest
    with pytest.raises(RuntimeError):cache([])
    assert cache([])=={'result':3}
    assert cache([])=={'result':3}
    assert len(calls)==3
