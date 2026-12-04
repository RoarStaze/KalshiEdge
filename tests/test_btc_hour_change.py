from kalshi_edge.bootstrap.btc_hour_change import calculate_change, integrate_hour_change
from kalshi_edge.bootstrap.dashboard_ui import PAGE

def test_signed_hour_change():
    assert calculate_change(60100, 7200, 60000, 3600)["delta"] == 100
    assert calculate_change(59900, 7200, 60000, 3600)["delta"] == -100
    assert calculate_change(60000, 7200, 60000, 3600)["percent"] == 0
    assert calculate_change(60600, 7200, 60000, 3600)["percent"] == 1

def test_missing_and_inaccurate_hour_anchors_rejected():
    assert calculate_change(60100, 7200, 60000, 3500)["status"] == "UNAVAILABLE"
    assert calculate_change(60100, 7200, 60000, 3601)["status"] == "UNAVAILABLE"
    assert calculate_change(60100, 7200, None, None)["status"] == "UNAVAILABLE"

def test_card_replaces_visible_flip_alert_without_breaking_legacy_ids():
    page=integrate_hour_change(PAGE)
    assert 'BTC · 1H CHANGE' in page
    assert 'id="btc-hour-change"' in page
    assert 'id="btc-hour-detail"' in page
    assert 'FLIP ALERTS</span>' not in page
    assert 'id="scalp-flip-alert"' in page
    assert '/api/btc/hour-change' in page
