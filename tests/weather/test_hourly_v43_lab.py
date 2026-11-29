from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v43_lab import fit_lab, probability, evaluate_lab
T=datetime(2026,11,1,tzinfo=timezone.utc)

def sample(i,lead=30):
    t=T+timedelta(hours=i);d=2. if i%2 else -2.
    row=dict(target_utc=t.isoformat(),asof=(t-timedelta(minutes=lead)).isoformat(),checked_at=(t+timedelta(minutes=10)).isoformat(),current=50.,mean=50.,sigma=1.,p=.5,strike=50.,actual=50.+d,outcome=int(d>0))
    return 'chicago',lead,row,dict(mean_f=50.,v21_delta_f=d,v23_obs_delta_f=d)

def replay(c,l,r,p):
    return dict(city=c,lead_minutes=l,target_utc=r['target_utc'],outcome=r['outcome'],probabilities={'V24':.5,'V30':.5})

def test_fit_chronological_and_forecast_label_independent():
    pool=[sample(i,l) for i in range(120) for l in (15,30)]
    cutoff=T+timedelta(hours=100)
    fit=fit_lab(pool,cutoff)
    assert fit['unique_settlements']==100
    changed=[(c,l,dict(r,actual=999.) if i>=200 else r,p) for i,(c,l,r,p) in enumerate(pool)]
    assert fit_lab(changed,cutoff)==fit
    for c,l,r,p in pool[200:]:
        for version in ('V43A','V43B'):
            q=probability(c,l,r,p,fit,version)
            assert q is not None and (q>=.5)==bool(r['outcome'])
            assert q==probability(c,l,dict(r,actual=999.,outcome=1-r['outcome']),p,fit,version)

def test_sparse_missing_and_duplicate():
    cutoff=T+timedelta(hours=100)
    c,l,r,p=sample(100)
    fit=fit_lab([sample(i) for i in range(20)],cutoff)
    assert probability(c,l,r,p,fit,'V43A') is None
    fit=fit_lab([sample(i) for i in range(100)],cutoff)
    assert probability(c,l,r,dict(p,v21_delta_f=None),fit,'V43B') is None
    with pytest.raises(ValueError,match='DUPLICATE'):fit_lab([sample(1),sample(1)],cutoff)

def test_group_selection_preserves_full_cohort_and_ignores_test_labels():
    pool=[sample(i) for i in range(100)]
    val=[sample(i) for i in range(100,140)];final=[sample(i) for i in range(140,160)]
    groups=[dict(meta=dict(city='chicago',lead_minutes=30),pairs=[(r,p) for c,l,r,p in pool+val+final])]
    tc=T+timedelta(hours=100)-timedelta(minutes=30);sc=T+timedelta(hours=140)-timedelta(minutes=30)
    v=[replay(*x) for x in val[:-1]];f=[replay(*x) for x in final]
    out,meta=evaluate_lab(groups,pool,tc,sc,v,f)
    assert len(out)==20 and meta['selected_groups']==1
    assert all((r['probabilities']['V43']>=.5)==bool(r['outcome']) for r in out)
    again,meta2=evaluate_lab(groups,pool,tc,sc,v,[dict(r,outcome=1-r['outcome']) for r in f])
    assert meta==meta2 and [r['probabilities'] for r in out]==[r['probabilities'] for r in again]
    unchanged,meta3=evaluate_lab(groups,pool,tc,sc,[],f)
    assert meta3['selected_groups']==0 and all(r['probabilities']['V43']==.5 for r in unchanged)
