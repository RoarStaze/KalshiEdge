from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v41_boosted import fit_boosted, boosted_probability
from kalshi_edge.weather.hourly_v40_analogue import evaluate_fold

T=datetime(2026,11,1,tzinfo=timezone.utc)

def sample(i, lead=30):
    t=T+timedelta(hours=i); d=2. if i%2 else -2.
    r=dict(target_utc=t.isoformat(),asof=(t-timedelta(minutes=lead)).isoformat(),checked_at=(t+timedelta(minutes=10)).isoformat(),current=50.,mean=50.,sigma=1.,p=.5,strike=50.,actual=50.+d,outcome=int(d>0))
    return 'chicago',lead,r,dict(mean_f=50.,v21_delta_f=d,v23_obs_delta_f=d)


def test_boosted_residual_learns_regimes_without_late_labels():
    pool=[sample(i,l) for i in range(120) for l in (15,30)]
    cutoff=T+timedelta(hours=100)
    fit=fit_boosted(pool,cutoff)
    assert fit['unique_settlements']==100 and fit['status']=='FITTED'
    for c,l,r,p in pool[200:]:
        q=boosted_probability(c,l,r,p,fit)
        assert q is not None and (q>=.5)==bool(r['outcome'])
        assert q==boosted_probability(c,l,dict(r,actual=999.,outcome=1-r['outcome']),p,fit)
    changed=[(c,l,dict(r,actual=999.) if i>=200 else r,p) for i,(c,l,r,p) in enumerate(pool)]
    assert fit_boosted(changed,cutoff)==fit


def test_insufficient_evidence_and_missing_inputs_abstain():
    c,l,r,p=sample(100)
    assert boosted_probability(c,l,r,p,fit_boosted([sample(i) for i in range(20)],T+timedelta(hours=100))) is None
    fit=fit_boosted([sample(i) for i in range(100)],T+timedelta(hours=100))
    assert boosted_probability(c,l,r,dict(p,v21_delta_f=None),fit) is None
    with pytest.raises(ValueError,match='DUPLICATE'):
        fit_boosted([sample(1),sample(1)],T+timedelta(hours=100))


def test_walkforward_preserves_v30_and_v40_and_scores_boosted_full_cohort():
    from kalshi_edge.weather.hourly_v29_walkforward import walkforward, VERSIONS
    groups=[dict(meta=dict(city='chicago',lead_minutes=l),pairs=[sample(i,l)[2:] for i in range(200)]) for l in (15,30)]
    def scorer(pairs,*,pool,city,lead,boundaries,audit):
        vs,ts,tc,sc=boundaries
        def row(r,probs):return dict(city=city,lead_minutes=lead,target_utc=r['target_utc'],outcome=r['outcome'],probabilities=probs,v30_probability=.5)
        return dict(status='RESEARCH_SCORED',walkforward_rows=[row(r,{v:.5 for v in VERSIONS}) for r,p in pairs if datetime.fromisoformat(r['target_utc'])>=ts],v40_validation_rows=[row(r,{'V30':.5}) for r,p in pairs if vs<=datetime.fromisoformat(r['target_utc'])<ts and datetime.fromisoformat(r['checked_at'])<=sc])
    old=walkforward(groups,scorer,full_coverage=True,analogue=True)
    new=walkforward(groups,scorer,full_coverage=True,analogue=True,boosted=True)
    assert old['coverage_complete']==new['coverage_complete']
    assert old['v40_analogue']==new['v40_analogue']
    assert new['v41_boosted']['metrics']['pairs']==new['planned_pairs']==200
    assert new['v41_boosted']['single_decision']['available_city_hours']==100
    assert new['v41_boosted']['metrics']['models']['V41']['accuracy']>.5
