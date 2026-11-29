"""V27: fixed nonlinear residual basis and settlement-balanced offline audit."""
from collections import defaultdict
from .hourly_v26_pooled import (
    CITIES, LEADS, stamp, finite, features, fit_pooled, forecast_pooled,
)


def nonlinear_features(city, lead, row, pred):
    x = features(city, lead, row, pred)
    if x is None:
        return None
    a, b, c = (v/4. for v in x[1:4])
    h = x[8]
    # Fixed bounded terms, penalized more strongly than the linear basis
    # through their smaller scale. No feature selection on held-out labels.
    extra = (a*a,b*b,c*c,a*b,a*c,b*c,abs(b)*h,abs(c)*h,
             b*x[6],b*x[7],c*x[6],c*x[7])
    return (*x,*(2.*v for v in extra))


def fit_nonlinear(pool, cutoff):
    return fit_pooled(pool, cutoff, feature_fn=nonlinear_features)


def forecast_nonlinear(city, lead, row, pred, base, fit):
    return forecast_pooled(city, lead, row, pred, base, fit,
                           feature_fn=nonlinear_features)


def balanced_metrics(rows):
    """Average horizons within each city/hour, then weight each hour equally."""
    events = defaultdict(list)
    seen = set()
    for r in rows:
        key = (r['city'],stamp(r['target_utc']))
        pair = (*key,r['lead_minutes'])
        if pair in seen:
            raise ValueError('DUPLICATE_AUDIT_PAIR')
        seen.add(pair)
        y,a,b = r['outcome'],r['old_p'],r['new_p']
        if (key[0] not in CITIES or pair[2] not in LEADS or y not in (0,1)
                or not finite(a,0,1) or not finite(b,0,1)):
            raise ValueError('INVALID_AUDIT_PAIR')
        events[key].append(((a-y)**2,(b-y)**2,int((a>=.5)==bool(y)),int((b>=.5)==bool(y))))
    if not events:
        return dict(status='INSUFFICIENT_EVIDENCE',pairs=0,unique_settlements=0)
    averages = [tuple(sum(col)/len(values) for col in zip(*values)) for values in events.values()]
    bo,bn,ao,an = (sum(col)/len(averages) for col in zip(*averages))
    return dict(status='RESEARCH_SCORED',pairs=len(seen),unique_settlements=len(events),
                old=dict(brier=bo,accuracy=ao),new=dict(brier=bn,accuracy=an))
