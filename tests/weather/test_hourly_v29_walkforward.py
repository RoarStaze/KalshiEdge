from datetime import datetime,timedelta,timezone
import pytest
from kalshi_edge.weather.hourly_v29_walkforward import walkforward, summarize, VERSIONS
T=datetime(2026,9,1,tzinfo=timezone.utc)

def groups(n=200):
    return [dict(meta=dict(city='chicago',lead_minutes=lead),pairs=[(dict(target_utc=(T+timedelta(hours=i)).isoformat(),asof=(T+timedelta(hours=i,minutes=-lead)).isoformat(),checked_at=(T+timedelta(hours=i,minutes=10)).isoformat(),outcome=i%2),{}) for i in range(n)]) for lead in (5,30)]

def test_global_fold_cutoffs_and_disjoint_targets():
    def scorer(pairs,*,pool,city,lead,boundaries,audit):
        vs,ts,tc,sc=boundaries
        assert audit and all(datetime.fromisoformat(r['checked_at'])<=tc and datetime.fromisoformat(r['target_utc'])<vs for _,_,r,_ in pool)
        assert tc<=vs and sc<=ts
        return {'walkforward_rows':[dict(city=city,lead_minutes=lead,target_utc=r['target_utc'],outcome=r['outcome'],probabilities={v:.8 if r['outcome'] else .2 for v in VERSIONS}) for r,_ in pairs if datetime.fromisoformat(r['target_utc'])>=ts]}
    report=walkforward(groups(),scorer)
    assert len(report['folds'])==3
    assert report['metrics']['pairs']==200
    assert report['metrics']['unique_city_hours']==100
    assert report['metrics']['models']['V27']['accuracy']==1
    assert report['scored_pairs']==report['planned_pairs']==200


def test_summary_balances_settlements_and_rejects_duplicate():
    def r(i,l,p):return dict(city='chicago',lead_minutes=l,target_utc=(T+timedelta(hours=i)).isoformat(),outcome=1,probabilities={v:p for v in VERSIONS})
    rows=[r(0,5,.9),r(0,30,.9),r(1,5,.1)]
    a=summarize(rows)['models']['V27']
    assert a['accuracy']==pytest.approx(2/3)
    assert a['balanced_accuracy']==pytest.approx(.5)
    with pytest.raises(ValueError,match='DUPLICATE'):summarize(rows+[rows[0]])


def test_missing_groups_report_coverage():
    report=walkforward(groups(),lambda *a,**kw:{})
    assert report['planned_pairs']==200 and report['scored_pairs']==0
    assert report['metrics']['status']=='INSUFFICIENT_EVIDENCE'
