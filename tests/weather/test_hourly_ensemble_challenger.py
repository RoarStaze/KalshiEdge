from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_ensemble_challenger import evaluate, predict, fit


def rows(n=180):
    t=datetime(2026,1,1,tzinfo=timezone.utc)
    out=[]
    for i in range(n):
        target=t+timedelta(hours=i+1)
        actual=40.+i%5
        out.append(dict(target_utc=target.isoformat(), asof=(target-timedelta(minutes=30)).isoformat(), checked_at=(target+timedelta(minutes=10)).isoformat(), model_kind='production', current=actual, mean=actual+1.5, sigma=1., p=.85, strike=actual+.5, actual=actual, outcome=0))
    return out


def test_corrects_bias_and_scores_saved_probability():
    r=evaluate(rows())
    assert r['status']=='RESEARCH_SCORED'
    assert r['candidate']['mae_f'] < r['incumbent']['mae_f']
    assert r['incumbent']['brier']==pytest.approx(.85**2)
    assert r['eligible_for_live_promotion'] is False


def test_prediction_does_not_use_future_outcomes():
    data=rows(); params=fit(data[:100], 'adaptive')
    a=predict(data[-1],params)
    assert a==predict({**data[-1], 'actual':999, 'outcome':1},params)


def test_reject_duplicate_target_and_delayed_training():
    data=rows()
    assert evaluate(data+[data[-1]])['status']=='INVALID_EVIDENCE'
    for r in data[:144]:
        r['checked_at']='2027-01-01T00:00:00+00:00'
    assert evaluate(data)['status']=='INSUFFICIENT_EVIDENCE'


def test_no_synthetic_accuracy_for_empty_data():
    assert evaluate([])['status']=='INSUFFICIENT_EVIDENCE'


def test_cli_default_database_path(tmp_path, monkeypatch, capsys):
    import sys
    from kalshi_edge.weather.hourly_ensemble_challenger import main
    import sqlite3
    db = tmp_path / 'data' / 'weather' / 'weatheredge.sqlite3'
    db.parent.mkdir(parents=True)
    with sqlite3.connect(db) as conn:
        conn.execute('CREATE TABLE sentinel (id INTEGER)')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, 'argv', ['hourly_ensemble_challenger'])
    assert main() == 0
    assert '"status": "NO_FROZEN_PAIRS"' in capsys.readouterr().out


def test_archive_transfer_preserves_version_counts_and_chronology():
    from kalshi_edge.weather.hourly_ensemble_challenger import evaluate_archive_transfer
    data=rows()
    for i,r in enumerate(data):
        r['source_config_version']=f'config-{i//60}'
    result=evaluate_archive_transfer(data)
    assert result['status']=='RESEARCH_SCORED'
    assert result['config_counts']=={'config-0':60,'config-1':60,'config-2':60}
    assert result['final_config_counts']=={'config-2':36}
    assert result['eligible_for_live_promotion'] is False
    assert result['original_publication_times_verified'] is False
    assert result['incumbent']['hours']==result['candidate']['hours']==36
    assert evaluate_archive_transfer(data+[data[-1]])['status']=='INVALID_EVIDENCE'


def test_archive_transfer_requires_config_identity_and_never_adds_physics():
    from kalshi_edge.weather.hourly_ensemble_challenger import evaluate_archive_transfer
    data=rows()
    assert evaluate_archive_transfer(data)['status']=='INVALID_EVIDENCE'
    for r in data:
        r['source_config_version']='config-0'
        r['physical']=r['actual']
    assert evaluate_archive_transfer(data)['status']=='INVALID_EVIDENCE'
