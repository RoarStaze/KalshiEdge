"""Read-only rolling one-hour BTC reference change, shared across BTC dashboards."""
from __future__ import annotations

import math
import re
import threading
import time
import httpx
from . import polymarket_us as p

SOURCE = "Polymarket US BTC reference"
_lock = threading.Lock()
_cache = None
_cache_at = 0.0


def calculate_change(current, current_ts, past, past_ts):
    unavailable = {"status":"UNAVAILABLE", "source":SOURCE}
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<=0
           for v in (current,current_ts,past,past_ts)):
        return unavailable
    # Only a causal observation within six seconds of exactly one hour earlier.
    if not 3600 <= current_ts-past_ts <= 3606:
        return unavailable
    delta = current-past
    return {"status":"OK","source":SOURCE,"current":current,"past":past,
            "current_ts":current_ts,"past_ts":past_ts,"delta":delta,
            "percent":delta/past*100}


def read_hour_change():
    global _cache,_cache_at
    with _lock:
        if _cache is not None and time.monotonic()-_cache_at<3:
            return dict(_cache)
        data={"status":"UNAVAILABLE","source":SOURCE}
        try:
            with httpx.Client(base_url=p.BASE,timeout=3,follow_redirects=False) as c:
                def history(start,end):
                    response=c.get("/v1/asset-prices/history",params={
                        "assets":"crypto:btc","from":start,"to":end,"bucket":p.BUCKET})
                    response.raise_for_status()
                    return response.json()
                now=int(time.time())
                payload=history(now-15,0)
                current,ts=p.parse_reference(payload,int(time.time()))
                if ts is not None:
                    target=ts-3600
                    past,past_ts=p.parse_reference(history(target-15,target),target)
                    if 0<=time.time()-ts<=10:
                        data=calculate_change(current,ts,past,past_ts)
        except (httpx.HTTPError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
            pass
        _cache,_cache_at=data,time.monotonic()
        return dict(data)


CARD = """<div class="scalp-flip-row btc-hour-card">
    <div class="scalp-monitor-row">
     <span class="scalp-monitor-title">BTC · 1H CHANGE</span>
     <span class="scalp-flip-status" id="btc-hour-change" role="status" aria-live="polite">—</span>
    </div>
    <div class="scalp-monitor-note" id="btc-hour-detail" style="margin-bottom:0">Loading one-hour price comparison…</div>
   </div>
   <div hidden style="display:none!important"><span id="scalp-flip-alert"></span><span id="scalp-flip-detail"></span></div>"""

STYLE = """
.forecast .btc-hour-card #btc-hour-change{font-size:clamp(12px,2.9cqw,20px);font-variant-numeric:tabular-nums;white-space:nowrap}
.forecast .btc-hour-card #btc-hour-change.up{color:#18dfa0!important}
.forecast .btc-hour-card #btc-hour-change.down{color:#ff647e!important}
.forecast .btc-hour-card #btc-hour-change.flat{color:#f5f9fc!important}
"""

SCRIPT = r"""<script>
(function(){
"use strict";
const value=document.getElementById("btc-hour-change"), detail=document.getElementById("btc-hour-detail");
if(!value||!detail||document.body.dataset.page!=="trade")return;
const money=v=>Math.abs(v).toLocaleString("en-US",{style:"currency",currency:"USD"});
function unavailable(){value.textContent="—";value.className="scalp-flip-status";detail.textContent="Waiting for fresh BTC reference and one-hour history.";}
async function update(){
 try{
  const r=await fetch("/api/btc/hour-change",{cache:"no-store",signal:AbortSignal.timeout(8000)});
  if(!r.ok)throw Error("Unavailable");
  const d=await r.json(),age=Date.now()/1000-d.current_ts;
  if(d.status!=="OK"||![d.current,d.past,d.delta,d.percent,d.current_ts,d.past_ts].every(Number.isFinite)||age<0||age>15||d.current_ts-d.past_ts<3600||d.current_ts-d.past_ts>3606){unavailable();return;}
  const sign=d.delta>0?"+":d.delta<0?"−":"";
  value.textContent=sign+money(d.delta)+" ("+sign+Math.abs(d.percent).toFixed(3)+"%)";
  value.className="scalp-flip-status "+(d.delta>0?"up":d.delta<0?"down":"flat");
  detail.textContent="1h ago "+money(d.past)+" · Now "+money(d.current)+" · "+d.source;
 }catch(e){unavailable();}
 finally{setTimeout(update,3000);}
}
update();
})();
</script>"""


def integrate_hour_change(page):
    # Retain hidden legacy IDs for the existing reversal monitor, without exposing
    # flip warnings or changing any underlying prediction/trading behavior.
    pattern=r'<div class="scalp-flip-row">\s*<div class="scalp-monitor-row">[\s\S]*?</div>\s*<div class="scalp-monitor-note" id="scalp-flip-detail"[^>]*>[\s\S]*?</div>\s*</div>'
    page,n=re.subn(pattern,lambda _:CARD,page,count=1)
    if n!=1:
        raise ValueError("BTC flip card layout changed")
    page=re.sub(r'<div class="scalp-monitor-disclaimer">Early flip warnings[^<]*</div>',"",page,count=1)
    return page.replace("</style>",STYLE+"</style>",1).replace("</body>",SCRIPT+"</body>",1)
