from datetime import datetime,timedelta,timezone
import pytest
from kalshi_edge.weather.hourly_v48_spatial import fit_spatial, probability, evaluate_spatial
T=datetime(2026,11,1,tzinfo=timezone.utc)


def sample(i,lead=30):
    t=T+timedelta(hours=i);d=2. if i%2 else -2.
    r=dict(target_utc=t.isoformat(),asof=(t-timedelta(minutes=lead)).isoformat(),checked_at=(t+timedelta(minutes=10)).isoformat(),source_config_version='a',current=50.,mean=50.,sigma=1.,strike=50.,actual=50.+d,outcome=int(d>0))
    p=dict(mean_f=50.,v21_delta_f=0.,v23_obs_delta_f=0.,observed_weight=1.,anchor_adjustment_f=0.,station_predictions_f={'KAAA1M':50.+d,'KBBB1M':50.-d,'KCCC1M':50.})
    return 'chicago',lead,r,p


def test_station_identity_learns_signal_hidden_by_city_average():
    pool=[sample(i,l) for i in range(120) for l in (15,30)];cutoff=T+timedelta(hours=100)
    fit=fit_spatial(pool,cutoff)
    assert fit['unique_settlements']==100
    for c,l,r,p in pool[200:]:
        q=probability(c,l,r,p,fit,'V48B')
        assert q is not None and (q>=.5)==bool(r['outcome'])
        assert q==probability(c,l,dict(r,actual=999.,outcome=1-r['outcome']),p,fit,'V48B')
    assert fit_spatial([(*x[:2],dict(x[2],actual=99.),x[3]) if i>=200 else x for i,x in enumerate(pool)],cutoff)==fit


def test_missing_or_unknown_membership_abstains():
    cutoff=T+timedelta(hours=100);c,l,r,p=sample(100)
    fit=fit_spatial([sample(i) for i in range(100)],cutoff)
    assert probability(c,l,r,dict(p,station_predictions_f={}),fit,'V48B') is None
    assert probability(c,l,dict(r,source_config_version='b'),p,fit,'V48B') is None
    assert probability(c,l,r,dict(p,station_predictions_f={'KAAA1M':50.,'KBBB1M':50.,'KDDD1M':50.}),fit,'V48B') is None
    with pytest.raises(ValueError,match='DUPLICATE'):fit_spatial([sample(1),sample(1)],cutoff)


def test_validation_only_full_cohort():
    pool=[sample(i) for i in range(100)];val=[sample(i) for i in range(100,140)];test=[sample(i) for i in range(140,160)]
    groups=[dict(meta=dict(city='chicago',lead_minutes=30),pairs=[(r,p) for c,l,r,p in pool+val+test])]
    tc=T+timedelta(hours=100)-timedelta(minutes=30);sc=T+timedelta(hours=140)-timedelta(minutes=30)
    def item(c,l,r,p):return dict(city=c,lead_minutes=l,target_utc=r['target_utc'],outcome=r['outcome'],probabilities={'V30':.5})
    v=[item(*x) for x in val[:-1]];f=[item(*x) for x in test]
    out,meta=evaluate_spatial(groups,pool,tc,sc,v,f)
    assert len(out)==20 and meta['selected_groups']==1
    assert all((r['probabilities']['V48']>=.5)==bool(r['outcome']) for r in out)
    again,meta2=evaluate_spatial(groups,pool,tc,sc,v,[dict(r,outcome=1-r['outcome']) for r in f])
    assert meta==meta2 and [r['probabilities'] for r in out]==[r['probabilities'] for r in again]
    assert all(r['probabilities']['V48']==.5 for r in evaluate_spatial(groups,pool,tc,sc,[],f)[0])
