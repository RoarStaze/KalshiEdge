"""Isolated Polymarket US BTC dashboard preview; never calls Kalshi trading APIs."""
from __future__ import annotations

import time
import threading
import httpx

from . import polymarket_us as p
from .polymarket_forecast import forecast, reference_samples
from .dashboard_ui import PAGE
from .site_pages import STYLE, MARKET_SELECTOR_STYLE, render_market_selector

_lock = threading.Lock()
_cache = None
_cache_at = 0.0


def read_snapshot(root=None, live_reader=None):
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
                "forecast": "NO_PREDICTION", "reason": "WAITING_FOR_MARKET"}
        try:
            with httpx.Client(base_url=p.BASE, timeout=2.0, follow_redirects=False) as client:
                def get(path, **kwargs):
                    response = client.get(path, **kwargs)
                    response.raise_for_status()
                    return response.json()
                try:
                    market_payload = get("/v1/market/slug/" + slug)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code != 404:
                        raise
                    rows = get("/v1/markets", params={"slug":slug}).get("markets", [])
                    if len(rows) != 1:
                        raise ValueError("No unique current-round market")
                    market_payload = {"market": rows[0]}
                data.update(p.parse_market(market_payload, slug, now))
                data["status"] = "MARKET FOUND"
                data["reason"] = "WAITING_FOR_FRESH_REFERENCE"
                try:
                    book_requested_ms = time.time_ns() // 1_000_000
                    data.update(p.parse_book(get("/v1/markets/" + slug + "/bbo"), slug, data["up_is_long"]))
                    data["book_observed_at_ms"] = book_requested_ms
                except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError) as exc:
                    data["status"] = "BOOK UNAVAILABLE"
                    data["book_reason"] = ("BOOK_HTTP_" + str(exc.response.status_code)
                                           if isinstance(exc,httpx.HTTPStatusError) else
                                           "BOOK_" + (str(exc)[:100] if isinstance(exc,ValueError) else type(exc).__name__))
                try:
                    observed = int(time.time())
                    series = get("/v1/asset-prices/history", params={"assets":"crypto:btc", "from":observed-300,
                                 "to":0, "bucket":p.BUCKET})
                    decision = int(time.time())
                    data["reference"], data["reference_ts"] = p.parse_reference(series, decision)
                    if root is not None and data["reference"] is not None:
                        live = live_reader(root, now_ns=decision*10**9) if live_reader is not None else {}
                        samples = reference_samples(series, decision)
                        data["reference_sample_count"] = len(samples)
                        data.update(forecast(root, data, samples, live, decision,
                                             exact_samples=reference_samples(series, decision, exact=True)))
                except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError) as exc:
                    data["status"] = "REFERENCE UNAVAILABLE"
                    data["reason"] = ("REFERENCE_HTTP_" + str(exc.response.status_code)
                                      if isinstance(exc,httpx.HTTPStatusError) else
                                      "REFERENCE_DATA_" + type(exc).__name__)
        except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError) as exc:
            data["status"] = "MARKET UNAVAILABLE"
            data["reason"] = ("MARKET_HTTP_" + str(exc.response.status_code)
                              if isinstance(exc,httpx.HTTPStatusError) else
                              "MARKET_DATA_" + (str(exc)[:100] if isinstance(exc,ValueError) else type(exc).__name__))
        # Discard a response that crossed a round boundary during network calls.
        if p.round_slug(int(time.time())) != slug:
            return {"status":"ROUND CHANGING", "forecast":"NO_PREDICTION",
                    "reason":"POLYMARKET_MODEL_NOT_VALIDATED"}
        if data["status"] == "MARKET FOUND" and (data["strike"] is None or data["reference"] is None):
            data["status"] = "WAITING FOR OFFICIAL DATA"
        _cache, _cache_at = dict(data), time.monotonic()
        return data


def _polymarket_nav(section):
    routes = (("trade", "/polymarket", "Trade"),
              ("history", "/polymarket/history", "History"),
              ("api", "/polymarket/api", "API"))
    links = []
    for key, url, title in routes:
        active = ' is-active" aria-current="page' if section == key else ''
        links.append(f'<a class="site-nav-link{active}" href="{url}">{title}</a>')
    return '<nav class="site-nav" aria-label="Polymarket navigation">' + "".join(links) + '</nav>'


def render_polymarket_page(trade_template=None):
    return _render_shared_page("trade", trade_template)


def render_polymarket_history_page(trade_template=None):
    return _render_shared_page("history", trade_template)


def _render_shared_page(section, trade_template=None):
    """Use the actual BTC document; remove every Kalshi behavior before use."""
    import re
    from .site_pages import render_site_page
    if trade_template is None:
        from .round_price_ui import integrate_round_price_hero
        from .manual_trade_ui import integrate_manual_trade
        from .api_credentials_ui import integrate_api_credentials
        from .scalp_paper_ui import integrate_paper_scalp
        trade_template = integrate_paper_scalp(integrate_api_credentials(
            integrate_manual_trade(integrate_round_price_hero(PAGE))))
    page = render_site_page(trade_template, section, include_predictor=False)
    # No Kalshi JS, network polling, inline event handlers, or order submission
    # survives on this route. Apply the shared Arctic theme after this function.
    page = re.sub(r"<script\b[^>]*>[\s\S]*?</script\s*>", "", page, flags=re.I)
    page = re.sub(r'\s+on[a-z]+\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', "", page, flags=re.I)
    page = re.sub(r"<(button|input|select|textarea)\b([^>]*?)>", 
                  lambda m: m.group(0) if re.search(r"\bdisabled\b", m.group(2)) 
                  else "<" + m.group(1) + " disabled" + m.group(2) + ">", page, flags=re.I)
    old_picker = render_market_selector("bitcoin")
    if old_picker not in page:
        raise ValueError("Shared market selector not found")
    page = page.replace(old_picker, render_market_selector("polymarket"), 1)
    page = page.replace(f'<body data-page="{section}">', f'<body data-page="{section}" data-market="polymarket">', 1)
    # Keep the real selector's Kalshi route intact; only replace the navigation.
    start = page.index('<nav class="site-nav"')
    end = page.index('</nav>', start) + len('</nav>')
    page = page[:start] + _polymarket_nav(section) + page[end:]
    # Do not globally rename Kalshi (the exchange picker must still say Kalshi).
    for before, after in (
        ("Current Bitcoin price compared with Kalshi price to beat", "Current Bitcoin price compared with Polymarket price to beat"),
        ("Kalshi BRTI · reference index", "Polymarket US · reference index"),
        ("Waiting for BRTI", "Waiting for Polymarket"),
        ("Manual real-money Kalshi Buy and Sell", "Polymarket order panel · read-only"),
        ("Connecting to Kalshi account…", "Polymarket account · see API"),
        ("Awaiting a live Kalshi market…", "Order placement is not enabled for Polymarket"),
        ("POSITION UPDATING", "POLYMARKET · MANUAL"),
        ("LIVE ACCOUNT", "MANUAL ACCOUNT"),
        ("Buy with 1-Click", "Preview buy"),
        ("UNREALIZED P/L —", "No position data loaded"),
        ("Figures shown are exchange-reported, not simulated.", "Manual orders require a preview and confirmation."),
    ):
        page = page.replace(before, after)
    page = re.sub(r"<footer>[\s\S]*?</footer>", 
                  "<footer>Polymarket US research preview. Research forecasts are not Polymarket-calibrated. Manual trading requires local opt-in.</footer>", page, count=1)
    page = page.replace("</style>", """
body[data-market="polymarket"] .site-nav-link[aria-disabled="true"]{opacity:.45;cursor:not-allowed}
body[data-market="polymarket"] #manual-submit:disabled{cursor:not-allowed}
</style>""", 1)
    if section == "history":
        page = page.replace("Loading history…", "No Polymarket forecasts have been recorded.")
        page = page.replace("Awaiting history data…", "No Polymarket forecasts have been recorded. Model validation is still pending.")
        page = page.replace("Awaiting settled directions", "No settled Polymarket forecasts")
        page = page.replace("Official Kalshi settlements only", "Official Polymarket settlements only")
        page = page.replace("Only settled ABOVE/BELOW", "Only settled UP/DOWN")
        page = page.replace("Recorded final forecasts", "Recorded Polymarket final forecasts")
        return page
    return page.replace("</body>", POLY_TRADE_SCRIPT + "</body>", 1)


POLY_TRADE_SCRIPT = r"""<script>
(function(){
"use strict";
const el=id=>document.getElementById(id);
const put=(id,v)=>{const node=el(id);if(node)node.textContent=v??"—";};
const usd=v=>Number.isFinite(v)?v.toLocaleString("en-US",{style:"currency",currency:"USD"}):"—";
const cents=v=>Number.isFinite(v)?(v*100).toFixed(1)+"¢":"—";
const local=t=>Number.isFinite(t)?new Date(t*1000).toLocaleTimeString():"—";
let end=null, referenceTs=null, lastObservedTs=null, lastObservedPrice=null, lastSlug=null, priceMovement=0;
function tone(id,base,value){const node=el(id);if(node)node.className=base+" "+value;}
function resetPriceTone(){tone("hero-current","hero-price-number","flat");tone("hero-change","hero-change","flat");}
const reasons={
 WAITING_FOR_FRESH_REFERENCE:"Waiting for fresh, observed BRTI prices",
 INSUFFICIENT_REFERENCE_HISTORY:"Collecting reference-price history",
 INCOMPLETE_SETTLEMENT_MINUTE:"Waiting for complete settlement-minute observations",
 UNVERIFIED_BRTI_SETTLEMENT_RULES:"Settlement rules could not be verified",
 WAITING_FOR_OFFICIAL_STRIKE:"Waiting for official price to beat"
};
function clearForecast(reason="Waiting for fresh market data"){
put("direction","WAITING");const direction=el("direction");if(direction)direction.className="direction waiting";
put("confidence","—");if(el("confidence-fill"))el("confidence-fill").style.width="0%";
put("direction-caption",reason);put("detail-reason",reason);put("detail-hash","—");put("detail-method","—");
}
function clearPrice(){put("hero-current","—");put("hero-delta","—");put("hero-pct","");resetPriceTone();clearForecast();}
function clear(){
end=null;referenceTs=null;
for(const id of ["hero-strike","hero-strike-time","hero-lock-at","hero-countdown"])put(id,"—");
clearPrice();put("manual-up","UP —");put("manual-down","DOWN —");
}
function clock(){
const now=Date.now()/1000;
if(end!==null&&now>=end){clear();return;}
if(referenceTs!==null&&(now-referenceTs>6||referenceTs>now+1)){clearPrice();tone("hero-price-freshness","hero-freshness","stale");put("hero-price-freshness","Reference stale");referenceTs=null;}
else if(referenceTs!==null){tone("hero-price-freshness","hero-freshness","fresh");put("hero-price-freshness","LIVE BRTI · "+Math.max(0,Math.round(now-referenceTs))+"s old");}
if(end===null){put("hero-countdown","—");return;}
const seconds=Math.max(0,Math.ceil(end-now));
put("hero-countdown",Math.floor(seconds/60)+":"+String(seconds%60).padStart(2,"0"));
}
put("direction","WAITING");
put("direction-caption","Waiting for Polymarket market and reference data.");
put("confidence","—");put("confidence-sub","Research transfer · not Polymarket-calibrated");
put("confidence-note","Research forecast only. Accuracy on Polymarket is not yet established.");
put("scalp-reversal-risk","UNAVAILABLE");put("scalp-reversal-detail","Polymarket model validation pending.");
put("scalp-flip-alert","UNAVAILABLE");put("scalp-flip-detail","Flip alerts are disabled on Polymarket.");
put("detail-status","RESEARCH TRANSFER");put("detail-reason","Waiting for valid inputs.");
let account=null, selected="down", action="buy", busy=false, currentMarket=null, accountAt=0, blocked=false;
const toggle=(id,show)=>el(id)?.classList.toggle("mt-hidden",!show);
const enable=(id,on)=>{if(el(id))el(id).disabled=!on;};
const money=v=>Number.isFinite(v)?usd(v):"—";
const validAccount=()=>account?.connected===true&&Date.now()-accountAt<15000;
const marketReady=()=>validAccount()&&currentMarket&&account?.market?.slug===currentMarket.slug&&Date.now()/1000<currentMarket.end-2&&account.position!==null;
function drawTrade(){
 const ready=marketReady(), pos=account?.position, sell=action==="sell";
 if(sell&&pos?.side)selected=pos.side;
 for(const key of ["buy","sell"])el("manual-"+key)?.classList.toggle("active",action===key);
 for(const key of ["up","down"]){
  el("manual-"+key)?.classList.toggle("active",selected===key);
  enable("manual-"+key,!busy&&!sell);
 }
 enable("manual-buy",!busy);enable("manual-sell",!busy);enable("manual-amount",!busy&&!sell);enable("manual-units",!busy&&!sell);
 toggle("manual-auto",false);toggle("manual-buy-inputbox",!sell);toggle("manual-sell-holding",sell);toggle("manual-pills",!sell);toggle("manual-payout-row",!sell);
 put("manual-sell-shares",pos?.available??"—");
 put("manual-inputunit",el("manual-units")?.value==="SHARES"?"shares":"$");
 put("manual-cash",validAccount()?money(account.cash):"—");put("manual-portfolio",validAccount()?money(account.asset_notional):"—");
 put("manual-account",validAccount()?"Polymarket US · "+(pos?.shares>0?pos.shares+" "+pos.side.toUpperCase()+" shares held":"No current position"):"Polymarket account · configure in API");
 const price=ready?account.market[selected+(sell?"_bid":"_ask")]:null;
 put("manual-odds",Number.isFinite(price)?cents(price):"—");put("manual-quote-label",sell?"Sell price":"Odds");
 put("manual-cost-label",sell?"Estimated proceeds":"Estimated cost incl. fee");
 let amount=Number(el("manual-amount")?.value), qty=0, total=null;
 if(ready&&Number.isFinite(price)&&price>0&&price<1){
  const step=Number(account.market.minimum);
  if(step>0){
   qty=sell?pos.available:el("manual-units").value==="SHARES"?amount:Math.max(0,Math.floor((amount-.01)/(price+.0695*price*(1-price))/step+1e-9)*step);
   if(Number.isFinite(qty)&&qty>0){
    const fee=Math.ceil(.0695*qty*price*(1-price)*100-1e-9)/100;
    total=sell?qty*price-fee:qty*price+fee;
   }
  }
 }
 put("manual-estimated",money(total));put("manual-payout",!sell&&qty>0?money(qty):"—");
 const can=!!(ready&&!busy&&!blocked&&!account.uncertain&&Number.isFinite(total)&&qty>0&&(!sell||pos?.available>0));
 enable("manual-submit",can);
 put("manual-submit",account?.enabled?(sell?"Review sell":"Review buy"):(sell?"Preview sell":"Preview buy"));
}
async function tradeRequest(path,data){
 const options={cache:"no-store"};
 if(data!==undefined){options.method="POST";options.headers={"Content-Type":"application/json","X-KalshiEdge-Action":"polymarket-manual"};options.body=JSON.stringify(data);}
 const response=await fetch("/api/polymarket/trade/"+path,options), result=await response.json();
 if(!response.ok)throw Error(result.error||"Polymarket request failed");
 return result;
}
async function accountRefresh(){
 if(!busy){
 try{account=await tradeRequest("status");accountAt=Date.now();
  if(!blocked)put("manual-status",account.uncertain?"Order outcome unknown — reconcile in Polymarket before continuing.":account.market_error||(!account.enabled?"Preview mode · live execution requires local opt-in":"Manual live orders · preview and confirm"));
 }catch(e){account=null;accountAt=0;if(!blocked)put("manual-status",e.message);}
 drawTrade();
 }
 setTimeout(accountRefresh,3000);
}
for(const key of ["buy","sell"])el("manual-"+key)?.addEventListener("click",()=>{action=key;drawTrade();});
for(const key of ["up","down"])el("manual-"+key)?.addEventListener("click",()=>{selected=key;drawTrade();});
el("manual-amount")?.addEventListener("input",drawTrade);el("manual-units")?.addEventListener("change",drawTrade);
el("manual-submit")?.addEventListener("click",async()=>{
 if(busy||!marketReady()||el("manual-submit").disabled)return;
 busy=true;drawTrade();let submitting=false;
 try{
  const d=await tradeRequest("preview",{slug:currentMarket.slug,action,side:selected,units:el("manual-units").value.toLowerCase(),amount:el("manual-amount").value});
  const summary=d.action.toUpperCase()+" "+d.side.toUpperCase()+" · "+d.quantity+" shares at "+cents(d.price)+" · estimated "+(d.action==="buy"?"cost ":"proceeds ")+money(d.estimated_total)+" (fees "+money(d.estimated_fee)+")";
  put("manual-status",summary);
  if(!d.enabled){put("manual-status","Preview verified · "+summary+" · No order placed");return;}
  if(!confirm("REAL POLYMARKET US ORDER\n"+summary+"\nUnfilled quantity cancels. Submit now?"))return;
  submitting=true;
  const result=await tradeRequest("submit",{token:d.token});
  blocked=result.status==="OUTCOME UNKNOWN";
  put("manual-status",result.status+(Number.isFinite(result.filled)?" · "+result.filled+" shares filled":"")+" · "+(result.order_id||"Check Polymarket account"));
 }catch(e){if(submitting)blocked=true;put("manual-status",e.message+(submitting?" · Reconcile before retrying.":""));}
 finally{busy=false;if(submitting)accountAt=0;drawTrade();}
});
put("manual-status","Connecting Polymarket account…");accountRefresh();drawTrade();
async function refresh(){
try{
const r=await fetch("/api/polymarket/live",{cache:"no-store"});
if(!r.ok)throw Error("Market data unavailable");
const d=await r.json();clear();currentMarket=null;
put("connection-label",d.status||"Unavailable");
put("hero-price-freshness",d.status||"Unavailable");
const reason=reasons[d.reason]||d.reason||"Waiting for fresh data";
clearForecast(reason+(d.reason==="INSUFFICIENT_REFERENCE_HISTORY"&&Number.isFinite(d.reference_return_count)?" ("+d.reference_return_count+"/120 returns)":""));
if(el("connection-label"))el("connection-label").title=d.book_reason||d.reason||"";
tone("hero-price-freshness","hero-freshness","stale");
if(!Number.isFinite(d.end)||d.end<=Date.now()/1000||d.status==="MARKET UNAVAILABLE"||d.status==="UNAVAILABLE"){document.dispatchEvent(new CustomEvent("kalshiedge:contract-quotes",{detail:null}));return;}
end=d.end;currentMarket=d;
if(lastSlug!==d.slug){lastSlug=d.slug;lastObservedTs=null;lastObservedPrice=null;priceMovement=0;}
put("hero-strike",usd(d.strike));
put("hero-strike-time",Number.isFinite(d.strike)?"Published Polymarket price to beat":"Waiting for official price to beat");
put("hero-lock-at",local(end-480));
put("price-source",d.index_symbol||"Polymarket US · reference index");
referenceTs=Number.isFinite(d.reference_ts)?d.reference_ts:null;
if(Number.isFinite(d.reference)&&referenceTs!==null&&Date.now()/1000-referenceTs<=6&&referenceTs<=Date.now()/1000+1){
const monotonic=lastObservedTs===null||referenceTs>lastObservedTs||(referenceTs===lastObservedTs&&d.reference===lastObservedPrice);
if(monotonic){
 if(lastObservedTs===null||referenceTs>lastObservedTs){
  priceMovement=lastObservedPrice===null?0:Math.sign(d.reference-lastObservedPrice);
  lastObservedTs=referenceTs;lastObservedPrice=d.reference;
 }
 put("hero-current",usd(d.reference));
 tone("hero-current","hero-price-number",priceMovement>0?"up":priceMovement<0?"down":"flat");
 if(Number.isFinite(d.strike)&&d.strike>0){
  const delta=d.reference-d.strike, sign=delta>0?"+":delta<0?"−":"";
  put("hero-delta",sign+usd(Math.abs(delta)));
  put("hero-pct","("+sign+(Math.abs(delta)/d.strike*100).toFixed(3)+"%)");
  tone("hero-change","hero-change",delta>0?"up":delta<0?"down":"flat");
  put("price-source","Polymarket BRTI · "+(delta>0?"ABOVE STRIKE":delta<0?"BELOW STRIKE":"AT STRIKE"));
 }
}else{referenceTs=null;put("hero-price-freshness","BRTI tick out of order");}
}
put("manual-up","UP "+cents(d.up_ask));put("manual-down","DOWN "+cents(d.down_ask));
document.dispatchEvent(new CustomEvent("kalshiedge:contract-quotes",{detail:{ticker:d.slug,up:d.up_ask,down:d.down_ask,observed_at_ms:d.book_observed_at_ms}}));
if(referenceTs!==null&&d.forecast==="RESEARCH_FORECAST"&&["UP","DOWN"].includes(d.direction)&&Number.isFinite(d.confidence)&&d.confidence>=.5&&d.confidence<=1&&Number.isFinite(d.forecast_ts)&&Date.now()/1000-d.forecast_ts<=8){
put("direction",d.direction);if(el("direction"))el("direction").className="direction "+d.direction.toLowerCase();put("confidence",(d.confidence*100).toFixed(1)+"%");if(el("confidence-fill"))el("confidence-fill").style.width=(d.confidence*100).toFixed(1)+"%";put("detail-method",d.forecast_method);put("detail-hash",d.model_hash);
put("direction-caption",d.forecast_method==="MATCHED_PROMOTED_MODEL"?"Matched champion · research transfer":"Promoted structural model · research transfer");
put("detail-reason",d.reason);put("detail-status",d.forecast_method);put("detail-probability",(d.confidence*100).toFixed(1)+"%");
}
}catch(e){currentMarket=null;clear();document.dispatchEvent(new CustomEvent("kalshiedge:contract-quotes",{detail:null}));put("connection-label","Unavailable");put("hero-price-freshness","Market data unavailable");}
finally{clock();drawTrade();setTimeout(refresh,1000);}
}
refresh();setInterval(clock,250);
})();
</script>"""


def render_polymarket_api_page():
    from .api_credentials_ui import STYLE as API_STYLE
    base_css = PAGE.split("<style>",1)[1].split("</style>",1)[0]
    css = "\n".join((base_css,STYLE,MARKET_SELECTOR_STYLE,API_STYLE))
    return """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>KalshiEdge · Polymarket API</title>
<style>""" + css + """</style></head><body data-page="api" data-market="polymarket">
<div class="shell"><header class="site-header">""" + render_market_selector("polymarket") + """
""" + _polymarket_nav("api") + """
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
