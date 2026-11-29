from datetime import datetime,timedelta,timezone
import pytest
from kalshi_edge.weather.hourly_v25_distribution import fit_distribution, calibrated_forecast

T=datetime(2026,11,28,12,tzinfo=timezone.utc)

def pairs(n=120):
    return [(dict(target_utc=(t:=T+timedelta(hours=i)).isoformat(),
                  asof=(t-timedelta(minutes=30)).isoformat(),
                  checked_at=(t+timedelta(minutes=10)).isoformat(),
                  actual=52.,strike=51.,outcome=1),{}) for i in range(n)]

def model_fit(rows):
    return {'rows':rows}

def model_predict(row,pred,fit):
    assert all(r['checked_at']<=row['asof'] for r,_ in fit['rows'])
    return dict(mean=50.,sigma=1.,p=.15865525393145707)

def test_walk_forward_errors_are_strictly_past():
    fit=fit_distribution(pairs(),model_fit,model_predict)
    assert fit['status']=='FITTED'
    assert fit['n']==72
    assert fit['errors']==[2.]*72

def test_probability_changes_but_temperature_forecast_does_not():
    fit=fit_distribution(pairs(),model_fit,model_predict)
    r,_=pairs(1)[0]
    base=dict(mean=50.,sigma=1.,p=.15865525393145707)
    q=calibrated_forecast(r,base,base,fit)
    assert q['p']>base['p']
    assert q['mean']==base['mean'] and q['sigma']==base['sigma']
    assert q==calibrated_forecast(dict(r,actual=-99.,outcome=0),base,base,fit)
    assert calibrated_forecast(dict(r,strike=53.),base,base,fit)['p']<q['p']

def test_sparse_and_missing_fit_falls_back():
    fit=fit_distribution(pairs(60),model_fit,model_predict)
    assert fit['status']=='INSUFFICIENT_EVIDENCE'
    base=dict(mean=50.,sigma=1.,p=.2)
    r,_=pairs(1)[0]
    assert calibrated_forecast(r,base,base,fit)==base
    assert calibrated_forecast(r,None,base,{'status':'FITTED','errors':[2.]*48})==base

def test_duplicate_targets_rejected():
    rows=pairs()
    with pytest.raises(ValueError,match='CHRONOLOGY'):
        fit_distribution(rows+[rows[-1]],model_fit,model_predict)
