from datetime import datetime, timedelta, timezone
import math
import pytest
from kalshi_edge.weather.hourly_v28_direct import fit_direct, forecast_direct

T = datetime(2026, 11, 1, tzinfo=timezone.utc)


def sample(i, lead=30):
    t = T + timedelta(hours=i)
    lamp = 2. if i % 2 else -2.
    actual = 50. + lamp
    row = dict(target_utc=t.isoformat(), asof=(t-timedelta(minutes=lead)).isoformat(),
               checked_at=(t+timedelta(minutes=10)).isoformat(), current=50.,
               mean=50., sigma=1., p=.5, strike=50., actual=actual,
               outcome=int(actual>=50.))
    return 'chicago', lead, row, dict(mean_f=50., v21_delta_f=lamp, v23_obs_delta_f=None)


def test_direct_classifier_generalizes_and_keeps_temperature():
    pool = [sample(i) for i in range(160)]
    fit = fit_direct(pool, T+timedelta(hours=120))
    assert fit['status']=='FITTED'
    for c,l,r,p in pool[120:]:
        q = forecast_direct(c,l,r,p,r,fit)
        assert (q['p']>=.5)==bool(r['outcome'])
        assert q['mean']==r['mean'] and q['sigma']==r['sigma']
        assert q==forecast_direct(c,l,dict(r,actual=999.,outcome=1-r['outcome']),p,r,fit)


def test_cutoff_and_settlement_weights():
    pool = [sample(i,l) for i in range(160) for l in (5,30)]
    cutoff = T+timedelta(hours=120)
    fit = fit_direct(pool,cutoff)
    assert fit['train_rows']==240 and fit['unique_settlements']==120
    changed = [(c,l,dict(r,outcome=1-r['outcome']) if r['checked_at']>cutoff.isoformat() else r,p) for c,l,r,p in pool]
    assert fit_direct(changed,cutoff)==fit


def test_sparse_and_invalid_inputs_keep_baseline():
    c,l,r,p=sample(3)
    fit=fit_direct([sample(i) for i in range(20)],T+timedelta(hours=120))
    assert fit['status']=='INSUFFICIENT_EVIDENCE'
    assert forecast_direct(c,l,r,p,r,fit)==r
    fit=fit_direct([sample(i) for i in range(120)],T+timedelta(hours=120))
    assert forecast_direct(c,l,r,dict(p,v21_delta_f=None),r,fit)==r
    assert forecast_direct(c,l,dict(r,p=math.nan),p,r,fit)==r


def test_probability_is_monotone_in_baseline_probability():
    fit=fit_direct([sample(i) for i in range(120)],T+timedelta(hours=120))
    c,l,r,p=sample(3)
    probs=[forecast_direct(c,l,dict(r,p=v),p,dict(r,p=v),fit)['p'] for v in (.01,.2,.5,.8,.99)]
    assert probs==sorted(probs)
