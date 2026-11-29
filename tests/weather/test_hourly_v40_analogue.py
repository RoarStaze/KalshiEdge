from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v40_analogue import fit_analogue, analogue_probability, evaluate_fold

T=datetime(2026,11,1,tzinfo=timezone.utc)

def sample(i, lead=30):
    t=T+timedelta(hours=i); d=2. if i%2 else -2.
    r=dict(target_utc=t.isoformat(),asof=(t-timedelta(minutes=lead)).isoformat(),checked_at=(t+timedelta(minutes=10)).isoformat(),current=50.,mean=50.,sigma=1.,p=.5,strike=50.,actual=50.+d,outcome=int(d>0))
    return 'chicago',lead,r,dict(mean_f=50.,v21_delta_f=d,v23_obs_delta_f=d)

def replay_row(c,l,r,p):
    return dict(city=c,lead_minutes=l,target_utc=r['target_utc'],outcome=r['outcome'],probabilities={'V24':.5,'V30':.5})

def test_analogue_predicts_both_regimes_and_excludes_late_labels():
    pool=[sample(i,l) for i in range(160) for l in (15,30)]
    cutoff=T+timedelta(hours=120)
    fit=fit_analogue(pool,cutoff)
    assert fit['unique_settlements']==120
    for c,l,r,p in pool[240:]:
        q=analogue_probability(c,l,r,p,fit)
        assert q is not None and (q>=.5)==bool(r['outcome'])
        assert q==analogue_probability(c,l,dict(r,actual=999.,outcome=1-r['outcome']),p,fit)
    changed=[(c,l,dict(r,actual=999.) if i>=240 else r,p) for i,(c,l,r,p) in enumerate(pool)]
    assert fit_analogue(changed,cutoff)==fit

def test_sparse_or_missing_features_abstain():
    c,l,r,p=sample(100)
    assert analogue_probability(c,l,r,p,fit_analogue([sample(i) for i in range(20)],T+timedelta(hours=100))) is None
    fit=fit_analogue([sample(i) for i in range(100)],T+timedelta(hours=100))
    assert analogue_probability(c,l,r,dict(p,v21_delta_f=None),fit) is None

def test_fold_selection_uses_validation_and_keeps_full_cohort():
    pool=[sample(i) for i in range(100)]
    val=[sample(i) for i in range(100,140)];test=[sample(i) for i in range(140,160)]
    groups=[dict(meta=dict(city='chicago',lead_minutes=30),pairs=[(r,p) for c,l,r,p in pool+val+test])]
    cutoff=T+timedelta(hours=100)-timedelta(minutes=30)
    selected_at=T+timedelta(hours=140)-timedelta(minutes=30)
    v=[replay_row(*x) for x in val[:-1]]; f=[replay_row(*x) for x in test]
    result,meta=evaluate_fold(groups,pool,cutoff,selected_at,v,f)
    assert len(result)==20 and meta['selected_groups']==1
    assert all((r['probabilities']['V40']>=.5)==bool(r['outcome']) for r in result)
    flipped=[dict(r,outcome=1-r['outcome']) for r in f]
    again,meta2=evaluate_fold(groups,pool,cutoff,selected_at,v,flipped)
    assert meta==meta2 and [r['probabilities'] for r in result]==[r['probabilities'] for r in again]
    unchanged,meta3=evaluate_fold(groups,pool,cutoff,selected_at,[],f)
    assert meta3['selected_groups']==0 and all(r['probabilities']['V40']==.5 for r in unchanged)


def test_walkforward_analogue_preserves_original_metrics_and_full_coverage():
    from kalshi_edge.weather.hourly_v29_walkforward import walkforward, VERSIONS
    groups=[dict(meta=dict(city='chicago',lead_minutes=l),pairs=[sample(i,l)[2:] for i in range(200)]) for l in (15,30)]
    def scorer(pairs,*,pool,city,lead,boundaries,audit):
        vs,ts,tc,sc=boundaries
        return dict(status='RESEARCH_SCORED',walkforward_rows=[dict(replay_row(city,lead,r,p),probabilities={v:.5 for v in VERSIONS},v30_probability=.5) for r,p in pairs if datetime.fromisoformat(r['target_utc'])>=ts],v40_validation_rows=[replay_row(city,lead,r,p) for r,p in pairs if vs<=datetime.fromisoformat(r['target_utc'])<ts and datetime.fromisoformat(r['checked_at'])<=sc])
    old=walkforward(groups,scorer,full_coverage=True)
    new=walkforward(groups,scorer,full_coverage=True,analogue=True)
    assert old['coverage_complete']==new['coverage_complete']
    assert new['v40_analogue']['metrics']['pairs']==new['planned_pairs']==200
    assert new['v40_analogue']['single_decision']['available_city_hours']==100
    assert new['v40_analogue']['metrics']['models']['V40']['accuracy']>.5
