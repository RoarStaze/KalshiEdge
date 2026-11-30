from kalshi_edge.weather.hourly_station_horizon import horizon_candidate, paired_comparison


def test_station_adjustment_only_at_midrange_horizons():
    for lead in (5, 15, 60):
        assert horizon_candidate(lead, 70.0, 71.0, .5) == (70.0, 0.0)
    for lead in (30, 45):
        assert horizon_candidate(lead, 70.0, 71.0, .5) == (71.0, .5)
    assert horizon_candidate(30, 70.0, 70.0, 0.0) == (70.0, 0.0)


def test_paired_comparison_balances_repeated_targets():
    rows=[('chicago',3600,15,1.,2.,1.,1.),
          ('chicago',3600,30,1.,0.,0.,0.),
          ('miami',3600,30,2.,4.,3.,3.)]
    out=paired_comparison(rows)
    assert out['resolved']==3
    assert out['city_hours']==2
    assert out['index_mae_f']==1.5
    assert out['fixed_station_mae_f']==2.5
    assert out['freshness_mae_f']==1.75
    assert out['horizon_mae_f']==1.75
    assert out['by_lead']['30']['horizon_mae_f']==1.5
    assert out['status']=='INSUFFICIENT_EVIDENCE'
    assert paired_comparison([])['horizon_mae_f'] is None
