from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v26_pooled import fit_pooled, forecast_pooled
from kalshi_edge.weather.hourly_v27_nonlinear import fit_nonlinear, forecast_nonlinear, balanced_metrics

T = datetime(2026, 11, 1, tzinfo=timezone.utc)


def sample(i):
    t = T + timedelta(hours=i)
    lamp = float(i % 9 - 4)
    actual = 50. + .2*lamp**2
    row = dict(target_utc=t.isoformat(), asof=(t-timedelta(minutes=30)).isoformat(),
               checked_at=(t+timedelta(minutes=10)).isoformat(), current=50.,
               mean=50., sigma=1., p=.5, strike=51., actual=actual,
               outcome=int(actual>=51.))
    return 'chicago', 30, row, dict(mean_f=50., v21_delta_f=lamp, v23_obs_delta_f=None)


def test_nonlinear_learns_curvature_on_later_rows():
    pool = [sample(i) for i in range(180)]
    cutoff = T + timedelta(hours=120)
    a, b = fit_pooled(pool, cutoff), fit_nonlinear(pool, cutoff)
    assert a['train_rows']==b['train_rows']==120
    old = new = 0.
    for c,l,r,p in pool[120:]:
        q = forecast_pooled(c,l,r,p,r,a)
        s = forecast_nonlinear(c,l,r,p,r,b)
        old += abs(q['mean']-r['actual'])
        new += abs(s['mean']-r['actual'])
    assert new < old
    changed = [(c,l,dict(r,actual=99.) if i>=120 else r,p) for i,(c,l,r,p) in enumerate(pool)]
    assert fit_nonlinear(changed,cutoff)==b


def test_sparse_or_missing_inputs_keep_baseline():
    c,l,r,p=sample(3)
    fit=fit_nonlinear([sample(i) for i in range(10)],T+timedelta(hours=100))
    assert forecast_nonlinear(c,l,r,p,r,fit)==r
    fit=fit_nonlinear([sample(i) for i in range(120)],T+timedelta(hours=120))
    assert forecast_nonlinear(c,l,r,dict(p,v21_delta_f=None),r,fit)==r


def test_balanced_metrics_equal_weight_each_settlement():
    rows=[dict(city='chicago',lead_minutes=lead,target_utc=T.isoformat(),outcome=1,old_p=.1,new_p=.9) for lead in (5,30)]
    rows.append(dict(city='chicago',lead_minutes=5,target_utc=(T+timedelta(hours=1)).isoformat(),outcome=1,old_p=.9,new_p=.1))
    result=balanced_metrics(rows)
    assert result['unique_settlements']==2 and result['pairs']==3
    assert result['old']['accuracy']==result['new']['accuracy']==.5
    assert result['old']['brier']==pytest.approx(.41)
    assert result['new']['brier']==pytest.approx(.41)
    with pytest.raises(ValueError,match='DUPLICATE'):
        balanced_metrics(rows+[rows[0]])
