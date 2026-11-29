"""V25: training-only walk-forward residual distribution for contract probability."""
from __future__ import annotations

import math
from datetime import datetime

MIN_FIT = 48
MIN_ERRORS = 24
BLOCK = 16
PRIOR_COUNT = 24.
BANDWIDTH = .35
BLEND = .5


def stamp(value):
    t = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if t.utcoffset() is None:
        raise ValueError('INVALID_CALIBRATION_CHRONOLOGY')
    return t


def finite(value, lo, hi):
    return type(value) in (float, int) and math.isfinite(value) and lo <= value <= hi


def fit_distribution(pairs, fit_model, predict_model):
    """Fit on expanding blocks; calibrate only genuinely earlier predictions."""
    ordered = sorted(pairs, key=lambda pair: stamp(pair[0]['target_utc']))
    times = [stamp(r['target_utc']) for r, _ in ordered]
    if len(set(times)) != len(times) or any(
        not stamp(r['asof']) < stamp(r['target_utc']) <= stamp(r['checked_at'])
        for r, _ in ordered
    ):
        raise ValueError('INVALID_CALIBRATION_CHRONOLOGY')
    errors = []
    for i in range(MIN_FIT, len(ordered), BLOCK):
        cutoff = stamp(ordered[i][0]['asof'])
        earlier = [(r, p) for r, p in ordered[:i] if stamp(r['checked_at']) <= cutoff]
        if len(earlier) < MIN_FIT:
            continue
        fitted = fit_model(earlier)
        for r, p in ordered[i:i+BLOCK]:
            if stamp(r['asof']) < cutoff:
                continue
            forecast = predict_model(r, p, fitted)
            if forecast is None or not (finite(r.get('actual'), -129, 159)
                    and finite(forecast.get('mean'), -129, 159)
                    and finite(forecast.get('sigma'), .001, 60)):
                continue
            e = (r['actual'] - forecast['mean']) / forecast['sigma']
            errors.append(max(-8., min(8., e)))
    return dict(status='FITTED' if len(errors) >= MIN_ERRORS else 'INSUFFICIENT_EVIDENCE',
                n=len(errors), errors=sorted(errors))


def tail(z):
    return .5 * math.erfc(z / math.sqrt(2.))


def calibrated_forecast(row, candidate, base, fit):
    """Calibrate the binary probability only; keep the baseline temperature moments."""
    if fit.get('status') != 'FITTED' or candidate is None:
        return dict(base)
    errors = fit['errors']
    if len(errors) < MIN_ERRORS or not all(finite(e, -8, 8) for e in errors):
        raise ValueError('INVALID_CALIBRATION_ERRORS')
    if not (finite(row.get('strike'), -129, 159) and finite(candidate.get('mean'), -129, 159)
            and finite(candidate.get('sigma'), .001, 60) and finite(base.get('p'), 0, 1)):
        return dict(base)
    z = (row['strike'] - candidate['mean']) / candidate['sigma']
    empirical = sum(tail((z-e)/BANDWIDTH) for e in errors)
    probability = (empirical + PRIOR_COUNT*tail(z))/(len(errors)+PRIOR_COUNT)
    return dict(base, p=(1-BLEND)*base['p']+BLEND*probability)
