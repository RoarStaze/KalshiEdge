"""V30: conservative adaptive policy and coverage-complete replay."""
from collections import defaultdict
from .hourly_v26_pooled import stamp, fit_pooled, forecast_pooled


def choose_blend(base, candidate):
    return (candidate['brier'] <= base['brier']-.002
            and candidate['log_loss'] < base['log_loss']
            and candidate['accuracy'] >= base['accuracy'])


def complete_rows(groups, pool, boundaries, stop, scored, versions, summarize):
    """Fill sparse groups using a separately validated pooled fallback.

    Existing model rows are retained; earlier labels alone choose the fallback.
    """
    vs, ts, tc, sc = boundaries
    by_group = defaultdict(dict)
    for row in scored:
        key = (row['city'],row['lead_minutes'])
        t = stamp(row['target_utc'])
        if t in by_group[key]:
            raise ValueError('DUPLICATE_COVERAGE_PAIR')
        by_group[key][t] = row
    sparse = []; full = []; validation = []
    for g in groups:
        city, lead = g['meta']['city'],g['meta']['lead_minutes']
        key = (city,lead)
        test = [(r,p) for r,p in g['pairs'] if stamp(r['target_utc'])>=ts
                and (stop is None or stamp(r['target_utc'])<stop)]
        if not test:
            continue
        if key in by_group:
            if set(by_group[key])!={stamp(r['target_utc']) for r,p in test}:
                raise ValueError('PARTIAL_COVERAGE_GROUP')
            for r,p in test:
                row=by_group[key][stamp(r['target_utc'])]
                full.append(dict(row,probabilities=dict(row['probabilities'],
                    V30=row.get('v30_probability',row['probabilities']['V24']))))
        else:
            sparse.extend((city,lead,r,p) for r,p in test)
            validation.extend((city,lead,r,p) for r,p in g['pairs']
                if vs<=stamp(r['target_utc'])<ts and stamp(r['checked_at'])<=sc)
    fit = fit_pooled(pool,tc) if sparse else {'status':'NOT_NEEDED'}
    def fallback_row(city,lead,r,p,enabled):
        probs={v:r['p'] for v in versions}
        candidate=forecast_pooled(city,lead,r,p,r,fit)['p'] if enabled else r['p']
        return dict(city=city,lead_minutes=lead,target_utc=r['target_utc'],outcome=r['outcome'],
                    probabilities=dict(probs,V30=candidate))
    # The audit helper uses its original version set. V24 temporarily represents
    # the candidate here, solely for this independent sparse validation gate.
    val_rows=[]
    for c,l,r,p in validation:
        row=fallback_row(c,l,r,p,True)
        row['probabilities']['V24']=row['probabilities'].pop('V30')
        val_rows.append(row)
    metrics=summarize(val_rows)
    accepted=False
    if fit['status']=='FITTED' and metrics['unique_city_hours']>=24:
        def balanced(v):
            return {k:metrics['models'][v]['balanced_'+k] for k in ('accuracy','brier','log_loss')}
        accepted=choose_blend(balanced('V14'),balanced('V24'))
    full.extend(fallback_row(c,l,r,p,accepted) for c,l,r,p in sparse)
    return full,dict(fallback_pairs=len(sparse),sparse_selected='POOLED_RIDGE' if accepted else 'V14',
                     sparse_validation=metrics,fit=fit)
