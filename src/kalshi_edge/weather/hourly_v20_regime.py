"""Small, regularized station-reliability model for historical research."""
from __future__ import annotations

import math
from collections import defaultdict

MIN_REGIME = 24
RIDGE = 4.0


def finite(x, lo, hi):
    if type(x) not in (int, float) or not math.isfinite(x) or not lo <= x <= hi:
        raise ValueError("INVALID_REGIME_INPUT")
    return float(x)


def regime_key(row, pred):
    """Only information known at the decision cutoff; no labels."""
    current = finite(row['current'], -129, 159)
    base = finite(row['mean'], -129, 159)
    physical = finite(pred['mean_f'], -129, 159)
    sigma = finite(row['sigma'], .001, 30)
    a, b = base-current, physical-current
    direction = 'neutral' if min(abs(a), abs(b)) < .1 else ('agree' if a*b > 0 else 'oppose')
    gap = 'near' if abs(base-physical) <= max(.5, sigma) else 'far'
    return direction + ':' + gap


def station_probability(row, pred):
    strike = finite(row['strike'], -129, 159)
    mean = finite(pred['mean_f'], -129, 159)
    sigma = finite(pred['sigma_f'], .001, 30)
    return .5*math.erfc((strike-mean)/(math.sqrt(2)*sigma))


def fit_weights(pairs, prior):
    """Fit a bounded convex blend per regime, shrunk toward training prior.

    Minimize sum of squared probability errors + RIDGE*(w-prior)**2.
    Sparse groups use the prior unchanged. Caller enforces chronological fit.
    """
    prior = finite(prior, 0, 1)
    grouped = defaultdict(list)
    for row, pred in pairs:
        key = regime_key(row, pred)
        base = finite(row['p'], 0, 1)
        outcome = finite(row['outcome'], 0, 1)
        if outcome not in (0., 1.):
            raise ValueError('INVALID_REGIME_OUTCOME')
        d = station_probability(row, pred)-base
        grouped[key].append((d, outcome-base))
    weights = {}
    counts = {}
    for key, values in sorted(grouped.items()):
        counts[key] = len(values)
        if len(values) >= MIN_REGIME:
            weight = (sum(d*y for d,y in values)+RIDGE*prior)/(sum(d*d for d,_ in values)+RIDGE)
            weights[key] = max(0., min(1., weight))
    return dict(prior=prior, weights=weights, counts=counts)


def weight_for(row, pred, fitted):
    key = regime_key(row, pred)
    return finite(fitted['weights'].get(key, fitted['prior']), 0, 1)
