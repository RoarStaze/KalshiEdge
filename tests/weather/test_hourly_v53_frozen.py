from datetime import datetime, timezone, timedelta
from kalshi_edge.weather.hourly_v53_frozen import compare, audit, START

def row(hour, lead, p, result, **kw):
    t=START+timedelta(hours=hour); a=t-timedelta(minutes=lead)
    return dict(city='miami',target_utc=t.isoformat(),asof=a.isoformat(),captured_at=a.isoformat(),lead_minutes=lead,shadow_probability_yes=p,result=result,policy_sha256='a'*64,baseline_sha256='b'*64,**kw)

def test_earliest_unresolved_is_not_replaced():
    out=compare([row(2,60,.99,None),row(2,15,.99,'yes'),row(3,60,.99,'yes')])
    m=out['prospective'][0]['models']['V30']
    assert (m['qualified'],m['verified'],m['unresolved'],m['correct'])==(2,1,1,1)
    assert m['accuracy'] is None

def test_fixed_calibration_and_separate_artifacts_and_periods():
    rows=[row(2,60,.11,'no'),row(3,60,.99,'yes'),row(-1,60,.99,'yes')]
    rows.append(dict(row(4,60,.99,'yes'),policy_sha256='c'*64))
    out=compare(rows)
    assert len(out['prospective'])==2 and len(out['pre_freeze'])==1
    g=out['prospective'][0]
    assert g['models']['V30']['qualified']==1
    assert g['models']['V53']['qualified']==2
    assert g['models']['V53']['correct']==2

def test_missing_db_is_not_created(tmp_path):
    p=tmp_path/'absent.sqlite3'
    assert audit(p)['state']=='NO_SHADOW_JOURNAL'
    assert not p.exists()
