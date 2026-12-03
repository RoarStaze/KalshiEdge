"""Isolated Polymarket US BTC dashboard preview; never calls Kalshi trading APIs."""
from __future__ import annotations

import time
import threading
import httpx

from . import polymarket_us as p
from .dashboard_ui import PAGE
from .site_pages import STYLE, MARKET_SELECTOR_STYLE, render_market_selector

_lock = threading.Lock()
_cache = None
_cache_at = 0.0


def read_snapshot():
    """Return only venue-specific, validated data. No model probability is fabricated."""
    global _cache, _cache_at
    with _lock:
        now = int(time.time())
        slug = p.round_slug(now)
        if _cache and _cache.get("slug") == slug and time.monotonic() - _cache_at < 1:
            return dict(_cache)
        data = {"slug": slug, "start": now // 900 * 900, "end": now // 900 * 900 + 900,
                "strike": None, "reference": None, "up_bid": None, "up_ask": None,
                "down_bid": None, "down_ask": None, "status": "UNAVAILABLE",
                "forecast": "NO_PREDICTION", "reason": "POLYMARKET_MODEL_NOT_VALIDATED"}
        try:
            with httpx.Client(base_url=p.BASE, timeout=2.0, follow_redirects=False) as client:
                def get(path, **kwargs):
                    response = client.get(path, **kwargs)
                    response.raise_for_status()
                    return response.json()
                data.update(p.parse_market(get("/v1/market/slug/" + slug), slug, now))
                data["status"] = "MARKET FOUND"
                try:
                    data.update(p.parse_book(get("/v1/markets/" + slug + "/bbo"), slug, data["up_is_long"]))
                except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError):
                    data["status"] = "BOOK UNAVAILABLE"
                try:
                    observed = int(time.time())
                    series = get("/v1/asset-prices/history", params={"assets":"crypto:btc", "from":observed-20,
                                 "to":0, "bucket":p.BUCKET})
                    data["reference"], data["reference_ts"] = p.parse_reference(series, int(time.time()))
                except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError):
                    data["status"] = "REFERENCE UNAVAILABLE"
        except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError):
            data["status"] = "MARKET UNAVAILABLE"
        # Discard a response that crossed a round boundary during network calls.
        if p.round_slug(int(time.time())) != slug:
            return {"status":"ROUND CHANGING", "forecast":"NO_PREDICTION",
                    "reason":"POLYMARKET_MODEL_NOT_VALIDATED"}
        if data["status"] == "MARKET FOUND" and (data["strike"] is None or data["reference"] is None):
            data["status"] = "WAITING FOR OFFICIAL DATA"
        _cache, _cache_at = dict(data), time.monotonic()
        return data


def render_polymarket_page():
    base_css = PAGE.split("<style>", 1)[1].split("</style>", 1)[0]
    css = "\n".join((base_css, STYLE, MARKET_SELECTOR_STYLE,
                     ".poly-panel{padding:25px;min-height:0}.poly-panel .market-data{margin-top:18px}.poly-panel .health-row{margin-top:12px}.poly-layout{margin-top:18px}"))
    selector = render_market_selector("polymarket")
    return """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>KalshiEdge · Polymarket BTC 15M</title>
<style>""" + css + """</style></head><body data-page="trade" data-market="polymarket">
<div class="shell"><header class="site-header">""" + selector + """
<nav class="site-nav" aria-label="Polymarket navigation"><a class="site-nav-link is-active" href="/polymarket" aria-current="page">Market</a><a class="site-nav-link" href="/polymarket/api">API</a></nav>
<div class="header-right"><span class="chip">READ-ONLY PREVIEW</span></div></header>
<main class="layout poly-layout" aria-label="Polymarket US Bitcoin 15-minute round">
<article class="card forecast"><div class="panel-label">POLYMARKET US · BTC 15M</div>
<div class="lock-banner pending"><div class="lock-heading">MODEL VALIDATION REQUIRED</div>
<div class="lock-desc">No Kalshi probabilities are presented as Polymarket predictions.</div></div>
<div class="direction waiting" id="direction">NO PREDICTION</div>
<div class="direction-caption">Awaiting venue-specific calibration and settlement validation.</div>
<div class="confidence-row"><div class="confidence-value">—</div><div><div class="confidence-label">Forecast probability</div><div class="confidence-sub">Not yet validated for this venue</div></div></div>
<div class="progress" aria-label="Forecast unavailable"><div style="width:0"></div></div>
<div class="two-times"><div><div class="time-label">Round closes in</div><div class="time-value" id="round-countdown">—</div></div>
<div class="right"><div class="time-label">Forecast checkpoint</div><div class="time-value" id="lock-time">—</div></div></div>
<details><summary>Forecast record details</summary><div class="detail-grid">
<span>Base model</span><strong>Promoted Kalshi BTC model (transfer pending)</strong>
<span>Final checkpoint</span><strong>480 seconds before close</strong>
<span>Model status</span><strong>Not deployed for Polymarket</strong></div></details></article>
<div class="context"><article class="card manual-trade poly-panel"><div class="context-title"><h2>Market snapshot</h2><span class="chip" id="market-state">SEARCHING</span></div>
<div class="market-ticker" id="market-ticker">Waiting for active market</div>
<div class="market-data">
<div class="datum"><div class="datum-label">Price to beat</div><div class="datum-number" id="strike">—</div><div class="datum-hint">Published Polymarket US price to beat</div></div>
<div class="datum"><div class="datum-label">Current BTC price</div><div class="datum-number" id="btc">—</div><div class="datum-hint">Venue asset-price feed · not a settlement guarantee</div></div>
<div class="datum"><div class="datum-label">UP bid / ask</div><div class="datum-number" id="up-book">—</div></div>
<div class="datum"><div class="datum-label">DOWN bid / ask</div><div class="datum-number" id="down-book">—</div></div>
</div><div class="health-row"><span>Reference index</span><strong id="index-symbol">—</strong></div>
<div class="health-row"><span>Current round closes</span><strong id="close-at">—</strong></div>
<div class="health-row"><span>Orders</span><strong>Disabled</strong></div>
<details><summary>Market rules</summary><p id="market-rules">—</p></details></article></div></main>
<footer>Polymarket US research preview. Forecast, training, settlement history and order placement are not enabled.</footer></div>
<script>
(function(){
const el=id=>document.getElementById(id);
const put=(id,v)=>{el(id).textContent=v??"—"};
const usd=v=>Number.isFinite(v)?v.toLocaleString("en-US",{style:"currency",currency:"USD"}):"—";
const cents=v=>Number.isFinite(v)?(v*100).toFixed(1)+"¢":"—";
const local=t=>Number.isFinite(t)?new Date(t*1000).toLocaleTimeString():"—";
let end=null;
function clear(){end=null;["market-ticker","strike","btc","up-book","down-book","index-symbol","close-at","lock-time","market-rules"].forEach(id=>put(id,"—"));}
function clock(){const seconds=end===null?null:Math.max(0,Math.ceil(end-Date.now()/1000));put("round-countdown",seconds===null?"—":Math.floor(seconds/60)+":"+String(seconds%60).padStart(2,"0"));if(seconds===0)clear();}
async function refresh(){try{const r=await fetch("/api/polymarket/live",{cache:"no-store"});if(!r.ok)throw Error("unavailable");const d=await r.json();clear();put("market-state",d.status);if(!Number.isFinite(d.end)||d.end<=Date.now()/1000)return;
end=d.end;put("market-ticker",d.slug);put("strike",usd(d.strike));put("btc",Number.isFinite(d.reference_ts)&&Date.now()/1000-d.reference_ts<=6?usd(d.reference):"—");put("up-book",cents(d.up_bid)+" / "+cents(d.up_ask));put("down-book",cents(d.down_bid)+" / "+cents(d.down_ask));put("index-symbol",d.index_symbol);put("close-at",local(end));put("lock-time",local(end-480));put("market-rules",d.rules);
}catch(e){clear();put("market-state","UNAVAILABLE");}finally{clock();setTimeout(refresh,1000);}}
refresh();setInterval(clock,250);
})();
</script></body></html>"""

def render_polymarket_api_page():
    from .api_credentials_ui import STYLE as API_STYLE
    base_css = PAGE.split("<style>",1)[1].split("</style>",1)[0]
    css = "\n".join((base_css,STYLE,MARKET_SELECTOR_STYLE,API_STYLE))
    return """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>KalshiEdge · Polymarket API</title>
<style>""" + css + """</style></head><body data-page="api" data-market="polymarket">
<div class="shell"><header class="site-header">""" + render_market_selector("polymarket") + """
<nav class="site-nav" aria-label="Polymarket navigation"><a class="site-nav-link" href="/polymarket">Market</a><a class="site-nav-link is-active" aria-current="page" href="/polymarket/api">API</a></nav>
<div class="header-right"><span class="chip">READ ONLY</span></div></header>
<main class="api-page"><div class="api-card"><p class="api-eyebrow">POLYMARKET US · ACCOUNT CONNECTION</p>
<h1 class="api-title">Connect your Polymarket account</h1>
<p class="api-intro">Enter your Polymarket US Key ID and Base64 Secret Key. Stored separately from Kalshi using Windows DPAPI. No order placement is enabled.</p>
<div id="poly-status" class="api-status waiting" role="status" aria-live="polite">Checking local storage…</div>
<form id="poly-form" class="api-form" autocomplete="off">
<label for="poly-key" class="api-label">API Key ID</label>
<input id="poly-key" class="api-input" autocomplete="off" maxlength="36" required spellcheck="false" placeholder="Key ID (UUID)">
<label for="poly-secret" class="api-label">Secret Key</label>
<input id="poly-secret" class="api-input" type="password" autocomplete="new-password" maxlength="128" required spellcheck="false" placeholder="Base64 secret">
<div class="api-actions"><button id="poly-save" class="api-button" disabled type="submit">Save encrypted locally</button>
<button id="poly-test" class="api-button secondary" disabled type="button">Test connection</button>
<button id="poly-delete" class="api-button secondary" disabled type="button">Delete saved keys</button></div></form>
<div class="market-data" style="margin-top:20px">
<div class="datum"><div class="datum-label">Cash balance (USD)</div><div class="datum-number" id="poly-cash">—</div></div>
<div class="datum"><div class="datum-label">Buying power (USD)</div><div class="datum-number" id="poly-power">—</div></div>
<div class="datum"><div class="datum-label">Asset notional (USD)</div><div class="datum-number" id="poly-assets">—</div></div></div>
<p class="api-fine">Saving validates the key format only. Test connection verifies authentication through a read-only balance request. Delete removes only the local copy; revoke exposed keys in the Polymarket developer portal.</p>
</div></main></div>
<script>
(function(){
"use strict";
const el=id=>document.getElementById(id), prefix="/api/polymarket/credentials/";
let busy=false,supported=false,stored=false;
function show(message,kind="waiting"){el("poly-status").textContent=message;el("poly-status").className="api-status "+kind;}
function controls(){el("poly-save").disabled=busy||!supported;el("poly-test").disabled=busy||!supported||!stored;el("poly-delete").disabled=busy||!supported||!stored;el("poly-key").disabled=busy||!supported;el("poly-secret").disabled=busy||!supported;}
function clearAmounts(){for(const id of ["poly-cash","poly-power","poly-assets"])el(id).textContent="—";}
function clearInputs(){el("poly-key").value="";el("poly-secret").value="";}
function usd(v){return Number.isFinite(v)?v.toLocaleString("en-US",{style:"currency",currency:"USD"}):"—";}
async function request(action,body){const options={cache:"no-store"};if(body!==undefined){options.method="POST";options.headers={"Content-Type":"application/json","X-KalshiEdge-Action":"polymarket-credentials"};options.body=JSON.stringify(body);}
const r=await fetch(prefix+action,options);const d=await r.json();if(!r.ok)throw Error(d.error||"Connection failed");return d;}
async function run(task){if(busy)return;busy=true;controls();try{await task();}catch(err){clearAmounts();show(err.message,"error");}finally{busy=false;controls();}}
el("poly-form").addEventListener("submit",e=>{e.preventDefault();if(!supported)return;run(async()=>{clearAmounts();show("Encrypting credentials locally…");const d=await request("save",{key_id:el("poly-key").value.trim(),secret:el("poly-secret").value.trim()});if(d.saved!==true)throw Error("Save not confirmed");stored=true;clearInputs();show("Saved locally. Select Test connection to verify authentication.","");});});
el("poly-test").addEventListener("click",()=>{if(!stored||!supported)return;run(async()=>{clearAmounts();show("Testing Polymarket US authentication…");const d=await request("test",{});if(d.connected!==true)throw Error("Authentication not confirmed");el("poly-cash").textContent=usd(d.cash);el("poly-power").textContent=usd(d.buying_power);el("poly-assets").textContent=usd(d.asset_notional);show("Connected · authenticated read-only balance request succeeded.","");});});
el("poly-delete").addEventListener("click",()=>{if(!stored||!supported||!confirm("Delete local Polymarket credentials?"))return;run(async()=>{const d=await request("delete",{});if(d.saved!==false)throw Error("Delete not confirmed");stored=false;clearInputs();clearAmounts();show("Local keys deleted.");});});
run(async()=>{const d=await request("status");supported=d.supported===true;stored=d.saved===true;show(!supported?"Windows DPAPI unavailable.":stored?"Encrypted keys saved. Test connection to verify.":"Enter your Polymarket US API keys.",supported?"waiting":"error");});
})();
</script></body></html>"""
