from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v31_confidence import confidence_audit

T=datetime(2026,11,1,tzinfo=timezone.utc)
def row(i,lead,p,y):
    return dict(city='chicago',lead_minutes=lead,target_utc=(T+timedelta(hours=i)).isoformat(),outcome=y,probabilities={'V14':p,'V24':p,'V30':p})


def test_threshold_counts_both_directions_and_no_prediction_changes():
    rows=[row(0,5,.92,1),row(0,30,.08,0),row(1,5,.92,0),row(2,5,.51,1)]
    audit=confidence_audit(rows)
    a=audit['models']['V30']['thresholds']['0.90']
    assert a['qualified_pairs']==3 and a['correct']==2
    assert a['coverage']==.75 and a['accuracy']==pytest.approx(2/3)
    assert a['qualified_city_hours']==2 and a['balanced_accuracy']==.5
    assert a['mean_confidence']==pytest.approx(.92)
    assert audit['models']['V30']['thresholds']['0.95']['accuracy'] is None
    assert audit['models']['V30']['thresholds']['0.50']['qualified_pairs']==len(rows)
    assert audit['eligible_for_live_promotion'] is False
    assert rows[0]['probabilities']['V30']==.92


def test_calibration_bins_include_endpoints_and_report_gap():
    rows=[row(0,5,.5,0),row(1,5,.6,1),row(2,5,1.,1),row(3,5,0.,1)]
    a=confidence_audit(rows)['models']['V24']
    assert sum(b['pairs'] for b in a['bins'])==4
    assert a['bins'][0]['pairs']==1 and a['bins'][1]['pairs']==1
    assert a['bins'][-1]['pairs']==2
    assert a['ece']==pytest.approx((.5+.4+1.)/4)


def test_invalid_duplicates_and_missing_probabilities_fail_closed():
    r=row(0,5,.8,1)
    with pytest.raises(ValueError,match='DUPLICATE'):confidence_audit([r,r])
    for p in (float('nan'),-1,1.1,None):
        invalid=dict(r,probabilities=dict(r['probabilities'],V30=p))
        with pytest.raises(ValueError,match='PROBABILITY'):confidence_audit([invalid])
    with pytest.raises(ValueError,match='PROBABILITY'):confidence_audit([dict(r,probabilities={})])
    assert confidence_audit([])['status']=='INSUFFICIENT_EVIDENCE'
