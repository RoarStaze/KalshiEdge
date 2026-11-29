from datetime import datetime,timedelta,timezone
import pytest
from kalshi_edge.weather.hourly_v46_ensemble import fit_ensemble, probability, evaluate_ensemble
T=datetime(2026,11,1,tzinfo=timezone.utc)

def sample(i,lead=30):
    t=T+timedelta(hours=i); d=2. if i%2 else -2.
    r=dict(target_utc=t.isoformat(),asof=(t-timedelta(minutes=lead)).isoformat(),checked_at=(t+timedelta(minutes=10)).isoformat(),current=50.,mean=50.,sigma=1.,strike=50.,actual=50.+d,outcome=int(d>0))
    return 'chicago',lead,r,dict(mean_f=50.,v21_delta_f=d,v23_obs_delta_f=-d)

def item(c,l,r,p):
    return dict(city=c,lead_minutes=l,target_utc=r['target_utc'],outcome=r['outcome'],probabilities={'V30':.5})

def test_convex_weights_and_chronology():
    pool=[sample(i,l) for i in range(120) for l in (15,30)]
    cutoff=T+timedelta(hours=100)
    fit=fit_ensemble(pool,cutoff)
    assert fit['unique_settlements']==100
    for m in fit['models'].values():
        for entry in m.values():
            assert sum(entry['weights'])==pytest.approx(1.) and min(entry['weights'])>=0
    assert fit_ensemble([(*x[:2],dict(x[2],actual=99.),x[3]) if i>=200 else x for i,x in enumerate(pool)],cutoff)==fit
    for c,l,r,p in pool[200:]:
        for version in ('V46A','V46B'):
            q=probability(c,l,r,p,fit,version)
            assert (q>=.5)==bool(r['outcome'])
            assert q==probability(c,l,dict(r,actual=99.,outcome=1-r['outcome']),p,fit,version)

def test_sparse_and_missing():
    cutoff=T+timedelta(hours=100);c,l,r,p=sample(100)
    assert probability(c,l,r,p,fit_ensemble([sample(i) for i in range(20)],cutoff),'V46A') is None
    fit=fit_ensemble([sample(i) for i in range(100)],cutoff)
    assert probability(c,l,r,dict(p,v21_delta_f=None),fit,'V46A') is None
    with pytest.raises(ValueError,match='DUPLICATE'):fit_ensemble([sample(1),sample(1)],cutoff)

def test_validation_selects_without_test_labels():
    pool=[sample(i) for i in range(100)];val=[sample(i) for i in range(100,140)];test=[sample(i) for i in range(140,160)]
    groups=[dict(meta=dict(city='chicago',lead_minutes=30),pairs=[(r,p) for c,l,r,p in pool+val+test])]
    tc=T+timedelta(hours=100)-timedelta(minutes=30);sc=T+timedelta(hours=140)-timedelta(minutes=30)
    v=[item(*x) for x in val[:-1]];f=[item(*x) for x in test]
    out,meta=evaluate_ensemble(groups,pool,tc,sc,v,f)
    assert len(out)==20 and meta['selected_groups']==1
    assert all((r['probabilities']['V46']>=.5)==bool(r['outcome']) for r in out)
    again,meta2=evaluate_ensemble(groups,pool,tc,sc,v,[dict(r,outcome=1-r['outcome']) for r in f])
    assert meta==meta2 and [r['probabilities'] for r in out]==[r['probabilities'] for r in again]
    assert all(r['probabilities']['V46']==.5 for r in evaluate_ensemble(groups,pool,tc,sc,[],f)[0])
