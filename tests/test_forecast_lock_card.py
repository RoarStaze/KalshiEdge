import re
import shutil
import subprocess

import pytest

from kalshi_edge.bootstrap.dashboard_ui import PAGE


def test_forecast_lock_above_position():
    assert PAGE.index('id="forecast-lock-banner"') < PAGE.index('id="lock-banner"')
    assert 'renderForecastLock(data);' in PAGE
    assert 'banner.dataset.positionVisible=confirmed?"true":"false";' in PAGE
    assert 'banner.dataset.positionVisible="true";' in PAGE
    assert 'body[data-market="polymarket"] #forecast-lock-banner' in PAGE


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js required")
def test_locked_direction_is_recorded_not_live_and_expires_at_close():
    logic = re.search(r"function forecastLockState\(data,now,previous\)\{[\s\S]*?\n\}", PAGE).group()
    code = logic + """
const close=1800000900000, checkpoint=close-480000, now=checkpoint+1000;
const data={market_ticker:"KXBTC15M-A",market_close_ts_ns:close*1e6,checkpoint_ts_ns:checkpoint*1e6,
 latest_prediction:{predicted_side:"BELOW"},final_forecast:{market_ticker:"KXBTC15M-A",checkpoint_seconds:480,
 forecast:"ABOVE",scheduled_ts_ns:checkpoint*1e6,directional_probability:.82}};
function check(actual,wanted){if(actual!==wanted)throw Error(actual+" != "+wanted);}
const locked=forecastLockState(data,now,null);
check(locked.direction,"UP");
check(forecastLockState({...data,final_forecast:null},now+2000,locked).direction,"UP");
check(forecastLockState(null,now+2000,locked).direction,"UP");
check(forecastLockState({...data,market_ticker:"KXBTC15M-B",final_forecast:null},now+2000,locked).direction,null);
check(forecastLockState(data,close,locked).direction,null);
check(forecastLockState({...data,final_forecast:{...data.final_forecast,forecast:"SKIP"}},now,null).direction,"SKIP");
check(forecastLockState({...data,final_forecast:{...data.final_forecast,market_ticker:"KXBTC15M-B"}},now,null).direction,null);
check(forecastLockState({...data,final_forecast:null},checkpoint-1000,null).state,"pending");
check(forecastLockState({...data,final_forecast:null},now,null).state,"missing");
"""
    subprocess.run(["node","-e",code],check=True)
