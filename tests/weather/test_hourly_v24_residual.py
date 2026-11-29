import math
import pytest
from kalshi_edge.weather.hourly_v24_residual import fit_residual, predict_residual, features


def example(i):
    lamp = (i % 9 - 4) / 2
    obs = (i % 7 - 3) / 2
    row = dict(current=50., mean=50., sigma=1., p=.5, strike=50.,
               actual=50. + 1.2*lamp + .4*obs, target_utc='2026-11-28T12:00:00+00:00')
    pred = dict(mean_f=50., sigma_f=1., v21_delta_f=lamp,
                v23_obs_delta_f=obs, observed_weight=1.)
    row['outcome'] = int(row['actual'] >= row['strike'])
    return row, pred


def test_residual_learns_temperature_movement():
    pairs = [example(i) for i in range(126)]
    fit = fit_residual(pairs)
    assert fit['status'] == 'FITTED'
    predictions = [predict_residual(r,p,fit) for r,p in pairs]
    assert sum(abs(q['mean']-r['actual']) for (r,_),q in zip(pairs,predictions)) < 25
    assert all(.5 <= q['sigma'] <= 2 for q in predictions)


def test_prediction_does_not_read_settlement():
    pairs = [example(i) for i in range(126)]
    fit = fit_residual(pairs)
    r,p = example(3)
    q = predict_residual(r,p,fit)
    changed = predict_residual(dict(r,actual=999.,outcome=1-r['outcome']),p,fit)
    for k in ('mean','sigma','p'):
        assert q[k] == changed[k]
    assert features(r,p) == features(dict(r,actual=-999.,outcome=0),p)


def test_sparse_and_missing_fields_fall_back():
    pairs = [example(i) for i in range(20)]
    fit = fit_residual(pairs)
    assert fit['status'] == 'INSUFFICIENT_EVIDENCE'
    r,p = example(3)
    assert predict_residual(r,p,fit) is None
    fit = fit_residual([example(i) for i in range(126)])
    assert predict_residual(r,dict(p,v21_delta_f=None),fit) is None
    assert features(r,dict(p,v23_obs_delta_f=None)) is not None


def test_invalid_features_are_unavailable():
    r,p = example(3)
    assert features(dict(r,sigma=0.),p) is None
    assert features(r,dict(p,v21_delta_f=math.nan)) is None
