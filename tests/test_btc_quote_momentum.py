import json
import shutil
import subprocess
import pytest
from kalshi_edge.bootstrap.btc_quote_momentum import MOMENTUM_LOGIC, integrate_quote_momentum
from kalshi_edge.bootstrap.dashboard_ui import PAGE

def test_momentum_card_replaces_old_card():
    html=integrate_quote_momentum(PAGE)
    assert 'id="btc-momentum"' in html
    assert "CONTRACT PRICE MOMENTUM" in html
    assert "FLIP ALERTS</span>" not in html
    assert "/api/btc/hour-change" not in html

@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js required for browser logic test")
def test_momentum_threshold_and_direction():
    cases=[
        ([[0,7600,2500],[3000,7800,2300],[6000,8000,2100]],6000,"RISING","up"),
        ([[0,4500,5600],[3000,4300,5800],[6000,4100,6000]],6000,"RISING","down"),
        ([[0,4700,5000],[3000,4900,5000],[6000,5000,5000]],6000,"MONITORING",None),
        ([[0,8300,1800],[3000,8200,1900],[6000,8000,2100]],6000,"MONITORING",None),
        ([[0,8000,2100],[3000,8000,2100],[6000,8000,2100]],6000,"MONITORING",None),
        ([[0,7600,2500],[3000,7800,2300],[6000,8000,2100]],10000,"UNAVAILABLE",None),
        ([[0,5100,5100],[3000,5200,5200],[6000,5300,5300]],6000,"AMBIGUOUS",None),
        ([[0,5100,5000],[1000,5200,4900]],1000,"COLLECTING",None),
        ([[0,4900,5200],[3000,5000,5100],[6000,5100,5000]],6000,"RISING","up"),
    ]
    code=MOMENTUM_LOGIC+"\nconst cases="+json.dumps(cases)+";\n"
    code+="""
for(const [rows,now,status,side] of cases){
 const result=assessMomentum(rows.map(([t,up,down])=>({t,up,down})),now);
 if(result.status!==status||(side&&result.side!==side))throw Error(JSON.stringify(result));
}
"""
    subprocess.run(["node","-e",code],check=True)
