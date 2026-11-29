from datetime import datetime, timedelta, timezone
import sqlite3
import pytest
from kalshi_edge.weather.hourly_v39_journal import freeze, validate_snapshot

T=datetime(2026,11,29,6,4,tzinfo=timezone.utc)
def row():
    return dict(city='chicago',ticker='KXTEMPCHIHS-26NOV2902-T42.99',target_utc=(T+timedelta(minutes=56)).isoformat(),asof=T.isoformat(),lead_minutes=60,strike_f=43.,baseline_probability_yes=.85,shadow_probability_yes=.38,policy_kind='V30_CHAIN',status='SHADOW_PROBABILITY',live_ready=False,real_orders_enabled=False)

def test_first_snapshot_is_immutable():
    c=sqlite3.connect(':memory:')
    assert freeze(c,row(),T,'a'*64,'b'*64)==1
    assert freeze(c,dict(row(),shadow_probability_yes=.99),T,'a'*64,'b'*64)==0
    raw,digest=c.execute('SELECT forecast_json,forecast_sha FROM weather_hourly_v30_shadow_snapshots').fetchone()
    assert validate_snapshot(raw,digest)['shadow_probability_yes']==.38
    with pytest.raises(ValueError):validate_snapshot(raw.replace('0.38','0.99'),digest)

def test_reject_invalid_and_late():
    c=sqlite3.connect(':memory:')
    assert freeze(c,row(),T+timedelta(hours=1),'a'*64,'b'*64)==0
    for r in [dict(row(),shadow_probability_yes=float('nan')),dict(row(),real_orders_enabled=True),dict(row(),lead_minutes=7)]:
        with pytest.raises(ValueError):freeze(c,r,T,'a'*64,'b'*64)


def test_score_paired_only_verified_labels_and_separates_fallback():
    from kalshi_edge.weather.hourly_v39_journal import score_rows
    r=row(); r['result']='no'
    second=dict(r,policy_kind='V14',shadow_probability_yes=.85)
    out=score_rows([r,second])
    assert out['advanced']['pairs']==1 and out['advanced']['shadow_correct']==1
    assert out['advanced']['baseline_correct']==0
    assert out['baseline_only']['pairs']==1 and out['baseline_only']['shadow_correct']==0
