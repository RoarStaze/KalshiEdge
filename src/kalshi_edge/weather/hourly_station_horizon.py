"""Frozen mid-horizon station hypothesis; temperature research only."""
from collections import defaultdict
from math import isfinite

MID_HORIZONS = (30, 45)
FIELDS = ('index_mae_f', 'fixed_station_mae_f', 'freshness_mae_f', 'horizon_mae_f')


def horizon_candidate(lead, baseline, fresh, weight):
    """Keep index-only outside 30/45 minutes; retain age-decay at those leads."""
    if lead not in MID_HORIZONS:
        return baseline, 0.0
    return fresh, weight


def _summary(rows):
    groups = defaultdict(list)
    for city, target, lead, *errors in rows:
        if len(errors) != 4 or not all(isfinite(e) and e >= 0 for e in errors):
            raise ValueError('INVALID_PAIRED_ERRORS')
        groups[(city, target)].append(errors)
    n = len(groups)
    out = dict(resolved=len(rows), city_hours=n, utc_days=len({t//86400 for _, t in groups}))
    for i, key in enumerate(FIELDS):
        out[key] = sum(sum(e[i] for e in group)/len(group) for group in groups.values())/n if n else None
    return out


def paired_comparison(rows):
    """All four models must have forecasts for exactly the same resolved row."""
    rows = list(rows)
    out = _summary(rows)
    out['by_lead'] = {str(lead): _summary([r for r in rows if r[2] == lead]) for lead in (5,15,30,45,60)}
    out['by_city'] = {city: _summary([r for r in rows if r[0] == city]) for city in sorted({r[0] for r in rows})}
    enough = out['city_hours'] >= 100 and out['utc_days'] >= 7 and all(out['by_lead'][str(m)]['city_hours'] >= 20 for m in MID_HORIZONS)
    out['status'] = 'RESEARCH_REVIEW_REQUIRED' if enough else 'INSUFFICIENT_EVIDENCE'
    out['live_promotion_allowed'] = False
    return out
