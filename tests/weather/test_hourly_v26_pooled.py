from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v26_pooled import training_pool, fit_pooled, forecast_pooled

T = datetime(2026, 11, 1, tzinfo=timezone.utc)


def group(city, lead, n=180, start=0):
    pairs = []
    for i in range(start, start+n):
        t = T + timedelta(hours=i)
        lamp = (i % 9 - 4) / 2
        obs = (i % 7 - 3) / 2
        actual = 50. + lamp + .3*obs
        row = dict(target_utc=t.isoformat(), asof=(t-timedelta(minutes=lead)).isoformat(),
                   checked_at=(t+timedelta(minutes=10)).isoformat(), current=50.,
                   mean=50., sigma=1., p=.5, strike=50., actual=actual,
                   outcome=int(actual>=50.))
        pred = dict(mean_f=50., v21_delta_f=lamp, v23_obs_delta_f=obs)
        pairs.append((row, pred))
    return dict(meta=dict(city=city, lead_minutes=lead), pairs=pairs)


def test_pool_excludes_protected_settlements_across_horizons():
    groups = [group('chicago', 5), group('chicago', 30, n=100), group('miami', 30)]
    pool = training_pool(groups)
    assert all(not (city=='chicago' and r['target_utc'] >= (T+timedelta(hours=60)).isoformat())
               for city, lead, r, p in pool)
    assert any(city=='miami' for city, lead, r, p in pool)
    with pytest.raises(ValueError, match='DUPLICATE'):
        training_pool(groups + [groups[0]])


def test_fit_cutoff_and_grouped_effective_sample_count():
    groups = [group('chicago', 5), group('chicago', 30), group('miami', 30)]
    cutoff = T+timedelta(hours=90)
    pool = training_pool(groups)
    fit = fit_pooled(pool, cutoff)
    assert fit['status']=='FITTED'
    assert fit['train_rows']==270
    assert fit['unique_settlements']==180
    # Later labels cannot affect the fitted parameters.
    changed = [(c,l,dict(r,actual=99.) if r['checked_at']>cutoff.isoformat() else r,p)
               for c,l,r,p in pool]
    assert fit_pooled(changed,cutoff)==fit


def test_pooled_prediction_learns_and_ignores_outcomes():
    groups = [group('chicago', 5), group('miami', 30)]
    fit = fit_pooled(training_pool(groups),T+timedelta(hours=90))
    r,p = groups[0]['pairs'][2]
    base=dict(r)
    q=forecast_pooled('chicago',5,r,p,base,fit)
    assert abs(q['mean']-r['actual']) < abs(base['mean']-r['actual'])
    assert q==forecast_pooled('chicago',5,dict(r,actual=99.,outcome=0),p,base,fit)
    assert forecast_pooled('chicago',5,r,dict(p,v21_delta_f=None),base,fit)==base


def test_sparse_pool_falls_back():
    fit=fit_pooled(training_pool([group('chicago',5,n=20)]),T+timedelta(hours=90))
    assert fit['status']=='INSUFFICIENT_EVIDENCE'
    r,p=group('chicago',5)['pairs'][0]
    assert forecast_pooled('chicago',5,r,p,r,fit)==r
