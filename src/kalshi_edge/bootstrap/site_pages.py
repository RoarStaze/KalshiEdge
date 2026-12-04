"""Three clean, routed presentations of the existing local KalshiEdge UI.

The current forecast/training/history render functions still expect their DOM
IDs. Keep inactive views mounted but hidden and stop unnecessary refresh loops.
No AutoTrader controls or credential inputs are injected into any route.
"""
from __future__ import annotations

from .site_motion import MOTION_STYLE, MOTION_MARKUP, MOTION_SCRIPT
from . import cheap_reversal_ui


# Only /train receives these helpers. API credential pages must never
# include browser storage writes, even for unrelated non-secret progress data.
TRAIN_STATUS_SESSION_HELPERS = r"""// Navigation uses real page URLs; preserve the last rendered training
// status across page loads in this tab. Restore for display only, then verify.
const TRAIN_STATUS_CACHE_KEY="kalshiedge.train.status.v1";
function saveTrainingSnapshot(info){
 try{
  if(!info||typeof info!=="object"||Array.isArray(info))return;
  sessionStorage.setItem(TRAIN_STATUS_CACHE_KEY,JSON.stringify({
   savedAt:Date.now(),status:info,
  }));
 }catch(err){/* Storage can be disabled; normal server polling still works. */}
}
function restoreTrainingSnapshot(){
 try{
  const raw=sessionStorage.getItem(TRAIN_STATUS_CACHE_KEY);
  if(!raw)return false;
  const snapshot=JSON.parse(raw);
  if(!snapshot||typeof snapshot!=="object"||
     !Number.isFinite(snapshot.savedAt)||
     snapshot.savedAt>Date.now()+60000||
     Date.now()-snapshot.savedAt>12*60*60*1000||
     !snapshot.status||typeof snapshot.status!=="object"||
     Array.isArray(snapshot.status))return false;
  renderTraining(snapshot.status);
  // Cached readiness cannot authorize a new training session.
  el("train-now").disabled=true;
  text("train-feedback",snapshot.status.run?.stage==="FAILED"?
   "Previous training failed · saved data preserved · checking latest worker status…":
   "Last known training progress · checking the active worker…");
  return true;
 }catch(err){return false;}
}
"""


STYLE = r"""/* KalshiEdge's routed, minimal three-page experience. */
:root{
 --bg:#080e13;--panel:#11191f;--panel2:#172128;--line:#273640;
 --text:#eff6f4;--muted:#98aab2;--mint:#23d9a7;--pink:#fb728c;
 --cyan:#74d2bb;--amber:#ebbe7d;--radius:20px;
 color-scheme:dark;
}
html{scroll-behavior:smooth}
/* Local panoramic artwork. The dashboard remains legible without the
   optional image: the last gradient is its native offline fallback. */
body{background:#020c10;position:relative;isolation:isolate}
body::before{
 content:"";position:fixed;inset:0;z-index:0;pointer-events:none;
 background-image:
  linear-gradient(180deg,rgba(0,7,11,.03) 0%,rgba(0,8,12,.12) 55%,rgba(0,8,12,.45) 100%),
  url("/assets/kalshiedge-neon-city.webp"),
  radial-gradient(ellipse at 50% 15%,#073f3b 0%,#061d26 54%,#020910 100%);
 background-repeat:no-repeat;
 background-position:center center,center center,center center;
 background-size:cover,cover,cover;
}
body::after{
 content:"";position:fixed;inset:0;z-index:0;pointer-events:none;
 background:linear-gradient(90deg,rgba(0,7,11,.08),rgba(0,10,14,.18) 25%,
  rgba(0,11,15,.24) 50%,rgba(0,10,14,.18) 75%,rgba(0,7,11,.08));
}
.shell{max-width:1510px;margin:auto;padding:0 30px 64px;position:relative;z-index:1}
/* Dark translucent market panels over the cyan/gold artwork. No full-screen blur. */
.site-nav{background:rgba(3,16,19,.91)!important;border-color:#1f756b75!important;
 box-shadow:0 8px 32px #000b,0 0 20px #20caa51b!important}
body[data-page="trade"] .forecast,
body[data-page="trade"] .context>.manual-trade{
 background:linear-gradient(155deg,rgba(2,27,30,.94),rgba(0,13,18,.96) 72%)!important;
 border-color:rgba(39,220,183,.43)!important;
 box-shadow:0 0 24px rgba(12,217,182,.14),0 24px 55px rgba(0,0,0,.6)!important;
}
/* Trade columns must have the same width and top/bottom boundaries. */
body[data-page="trade"] .layout>.forecast,
body[data-page="trade"] .layout>.context{min-width:0;min-height:0;align-self:stretch;margin:0}
body[data-page="trade"] .layout>.context>.manual-trade{margin:0;box-sizing:border-box}
body[data-page="trade"] .forecast .hero-price-surface{background:rgba(3,23,27,.89)}
body[data-page="train"] .training-card,
body[data-page="history"] .card,
body[data-page="api"] .card{
 background:linear-gradient(150deg,rgba(5,23,28,.94),rgba(5,16,22,.97))!important;
 border-color:rgba(37,164,139,.37)!important;
 box-shadow:0 20px 55px #0009,0 0 19px #0cd8ac10!important;
}
@media(max-width:700px){
 body::before{background-position:center center,center center,center center}
 body::after{background:rgba(0,9,13,.34)}
}
.site-header{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);
 gap:22px;align-items:center;padding:22px 0;border-bottom:1px solid #ffffff18}
.identity{width:max-content;text-decoration:none;color:inherit}
.identity:hover .mark{transform:translateY(-2px) rotate(-3deg);box-shadow:0 10px 30px #28d6a01e}
.mark{background:linear-gradient(145deg,#24d8a6,#73dac6);border-radius:13px;
 color:#061915;width:42px;height:42px;font-size:23px;box-shadow:0 2px 18px #18bf8820;transition:transform .25s,box-shadow .25s}
.name{font-size:16px;letter-spacing:1.5px;font-weight:850}
.tag{letter-spacing:1.5px;font-size:9px}
.site-nav{display:flex;justify-content:center;gap:6px;padding:5px;background:#111a20;
 border:1px solid #26363d;border-radius:15px;box-shadow:0 8px 22px #0002}
.site-nav-link{min-width:99px;padding:11px 22px;border-radius:10px;text-decoration:none;
 font-weight:700;font-size:13px;letter-spacing:.15px;color:#9daeb5;
 text-align:center;transition:background .2s,color .2s,transform .2s}
.site-nav-link:hover{color:#f4fffa;background:#24343b;transform:translateY(-1px)}
.site-nav-link.is-active{background:#214137;color:#68ecc0;box-shadow:inset 0 0 0 1px #3b7c62a0}
.site-nav-link:focus-visible{outline:2px solid var(--mint)}
.header-right{justify-self:end;gap:10px;color:#a5b9bc;font-size:11px;white-space:nowrap}
.header-right .chip{background:#142c27;border-color:#28594b;color:#8eeac6;font-weight:800;letter-spacing:.7px}
.status-indicator.on{background:var(--mint);box-shadow:0 0 12px #23d9a755}
.section-intro{margin:38px 0 24px}
.eyebrow{color:#68c5ac;font-size:10px;letter-spacing:2px}
h1{font-size:clamp(30px,3.7vw,49px);font-weight:760;letter-spacing:-1.9px;line-height:1.13;margin:11px 0}
.subtitle{font-size:13px;color:#96aab1;line-height:1.75;max-width:780px}
.layout{grid-template-columns:repeat(2,minmax(0,1fr));gap:22px;align-items:stretch}
.card{background:linear-gradient(150deg,#141e24,#0f161c);border:1px solid #29363e;
 box-shadow:0 14px 50px #0000002b;border-radius:20px}
.forecast{min-height:665px;padding:26px 25px 24px;border-top:1px solid #367c6c}
.panel-label{color:#91dfc6}
.forecast .hero-price-surface{background:#0d1920;border:1px solid #273e44;border-radius:15px}
.forecast .hero-clock-panel{background:#222321;border-color:#67513b}
.forecast .lock-banner{background:#25251f;border-color:#6a5a3b;border-left-color:#e4b16b;border-radius:11px}
.forecast .lock-banner.pending{background:#1d2526;border-color:#4c5a57;border-left-color:#7ca69a}
.forecast .lock-banner.locked{background:#12372e;border-color:#316c57;border-left-color:#55c7a0}
.forecast .direction{font-weight:330}
.forecast .direction.up{color:#3fdfaf}.forecast .direction.down{color:#ff7b91}
.forecast .progress{background:#25383a}.forecast .progress>div{background:#46d5a8}
.forecast .record-note{background:#10221f;border-color:#315c50;border-left-color:#55c8a5}
.context{min-width:0;display:flex;flex-direction:column}
.context>.context-header,.context>.health{display:none!important}
.context>.manual-trade{min-height:100%;height:100%;background:linear-gradient(165deg,#15191e,#111519);
 border-color:#30383e;border-radius:20px;box-shadow:0 14px 50px #0000002b}
.manual-trade .mt-top{border-bottom-color:#2a3438}
/* Avoid stray grey hairline seams between rounded header controls and the
   two Trade cards. Keep the surrounding card borders and focus indicators. */
body[data-page="trade"] .site-header{border-bottom:0}
body[data-page="trade"] .manual-trade .mt-top{border-bottom:0}
.manual-trade .mt-pills{border-color:#34413f}
.manual-trade .mt-inputbox{border-color:#384246;background:#10191b}
.manual-trade .mt-action{background:#28d2a0;border:0;outline:0;box-shadow:0 10px 28px #18c98c1b;
 transition:transform .2s,filter .2s,box-shadow .2s}
.manual-trade .mt-action:hover:not(:disabled){transform:translateY(-1px);filter:brightness(1.06);
 box-shadow:0 12px 32px #18c98c30}
.manual-trade .mt-action:disabled{opacity:.48}
.manual-trade .mt-action.sell{background:#e3ece9}
.manual-trade .mt-row .mt-big{color:#eafaf1}
.manual-trade .mt-title{margin-bottom:24px}
.training-card{margin-top:0;border-top:1px solid #317b68}
.training-step{background:#111e22;border-color:#2d4444;border-radius:14px}
.training-step.active{background:#18372e;border-color:#3b9a76}
.training-count{background:#101c20;border-color:#2c4545;border-radius:12px}
.training-pill{background:#15352c;border-color:#36775d}
.train-button{border-radius:12px;background:#39d6a9;transition:filter .2s,transform .2s}
.train-button:hover:not(:disabled){transform:translateY(-1px)}
.history-header{margin:0 0 24px}
.history-header h2{letter-spacing:-.7px}
.kpi{padding:25px 22px}
.kpi-num{font-size:36px;font-weight:760}
.history-section{border-radius:18px}
.filter{background:#172328;border-color:#34484e;border-radius:10px}
th{background:#152329;color:#a8c0c0}
td{border-top-color:#27363d}
tr:hover td{background:#18292d}
footer{color:#81969a;max-width:1080px;margin:27px 0 0;font-size:11px}
body[data-page="trade"] .training-card,
body[data-page="trade"] .history-view,
body[data-page="train"] .layout,
body[data-page="train"] .history-view,
body[data-page="history"] .layout,
body[data-page="history"] .training-card{display:none!important}
body[data-page="history"] .history-view{display:block}
body[data-page="train"] .training-card{display:block}
@media (max-width:1100px){
 .site-header{grid-template-columns:minmax(0,1fr) auto;row-gap:18px}
 .site-nav{grid-column:1/-1;grid-row:2;justify-self:center}
 .header-right{grid-column:2;grid-row:1}
 .layout{grid-template-columns:minmax(0,1fr);gap:18px}
 .forecast{min-height:0}.context>.manual-trade{min-height:590px}
}
@media (max-width:700px){
 .shell{padding:0 15px 45px}
 .site-header{padding:17px 0;gap:15px}
 .identity .tag{display:none}
 .name{font-size:14px}
 .header-right .chip{display:none}
 .header-right{font-size:10px}
 .site-nav{width:100%;justify-self:stretch}
 .site-nav-link{flex:1;min-width:0;padding:12px 8px;font-size:13px}
 .section-intro{margin:26px 0 19px}
 .forecast{padding:19px}
 .training-card{padding:20px 17px}
 .history-header{margin:0 0 19px}
 .kpis{grid-template-columns:repeat(2,minmax(0,1fr))}
 .kpi{padding:17px}
 .kpi-num{font-size:26px}
 .context>.manual-trade{min-height:540px}
}
/* Both Train surfaces are peers: the old 22px/20px default margins
   caused a visibly offset top edge in viewport/fallback layouts. */
body[data-page="train"] .training-forward,
body[data-page="train"] .training-live-panel{margin:0!important;box-sizing:border-box;align-self:stretch;min-width:0}
/* Train: fit the two actual dashboard surfaces within one desktop viewport.
   The previous full-width vertical stack was taller than the screen even at
   1080p. Keep all seven stages and action buttons visible without page scroll.
   Narrow/short viewports retain natural scrolling rather than clipping UI. */
@media(min-width:1101px) and (min-height:761px){
 body[data-page="train"]{height:100dvh;overflow:hidden}
 body[data-page="train"] .shell{display:flex;flex-direction:column;height:100dvh;
  max-height:100dvh;padding-bottom:12px}
 body[data-page="train"] .site-header{flex:none;padding:10px 0}
 body[data-page="train"] .training-card{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));
  grid-template-rows:auto minmax(0,1fr);gap:12px;flex:1;min-height:0;align-items:stretch;
  margin:0;padding:14px 16px;overflow:hidden;align-content:stretch}
 body[data-page="train"] .training-head{grid-column:1/-1;grid-row:1;min-height:0;gap:12px}
 body[data-page="train"] .training-head h2{font-size:20px;margin:3px 0}
 body[data-page="train"] .training-head .subtitle{font-size:11px;line-height:1.25}
 body[data-page="train"] .training-head-controls{gap:8px}
 body[data-page="train"] .training-model-identity{min-width:128px;padding:5px 9px}
 body[data-page="train"] .training-model-identity strong{font-size:18px}
 body[data-page="train"] .training-model-identity small{font-size:9px;line-height:1.2}
 body[data-page="train"] .training-forward{grid-column:1;grid-row:2;min-height:0;min-width:0;
  margin:0;padding:13px 15px;overflow:hidden;align-self:stretch}
 body[data-page="train"] .training-live-panel{grid-column:2;grid-row:2;min-height:0;min-width:0;
  margin:0;padding:13px 15px;overflow:hidden;align-self:stretch}
 body[data-page="train"] .training-forward-head{gap:7px}
 body[data-page="train"] .training-forward-numbers{margin-top:5px;font-size:11px}
 body[data-page="train"] .training-big-percent{font-size:22px}
 body[data-page="train"] .training-bar{margin:9px 0 7px}
 body[data-page="train"] .training-forward-note{font-size:11px;line-height:1.35;margin:6px 0;overflow-wrap:anywhere}
 body[data-page="train"] .training-launch{gap:10px;margin-top:10px;padding-top:10px}
 body[data-page="train"] .training-launch h3{font-size:15px}
 body[data-page="train"] .training-launch p{font-size:11px;line-height:1.35}
 body[data-page="train"] .training-actions{gap:6px}
 body[data-page="train"] .training-actions button{padding:9px 11px;font-size:11px}
 body[data-page="train"] .training-launch .train-button{min-width:94px;padding:9px 11px}
 body[data-page="train"] .training-live-head h3{font-size:16px;margin:2px 0 0}
 body[data-page="train"] .training-worker-bar{margin-top:9px}
 body[data-page="train"] .training-stage-list{grid-template-columns:repeat(7,minmax(0,1fr));
  gap:5px;margin-top:9px}
 body[data-page="train"] .training-stage{padding:8px 5px;min-height:56px;overflow-wrap:anywhere}
 body[data-page="train"] .training-stage .step-id{font-size:8px;letter-spacing:0}
 body[data-page="train"] .training-stage .step-name{font-size:10px;line-height:1.2;margin-top:5px}
 body[data-page="train"] .training-dataset-bar{margin:5px 0 7px}
 body[data-page="train"] .training-comparison{gap:7px;margin-top:8px}
 body[data-page="train"] .training-metric{padding:8px}
 body[data-page="train"] .training-metric strong{font-size:18px;margin-top:4px}
 body[data-page="train"] .training-metric small{font-size:10px;line-height:1.25}
 body[data-page="train"] .training-outcome{padding:9px 10px;margin-top:8px;
  font-size:11px;line-height:1.35;max-height:15vh;overflow-y:auto;overflow-wrap:anywhere}
 body[data-page="train"] .train-feedback{font-size:11px;line-height:1.3;margin-top:5px;overflow-wrap:anywhere}
 body[data-page="train"] footer{display:none!important}
}
@media(max-width:1100px), (max-height:760px){
 body[data-page="train"]{height:auto;overflow-y:auto}
 body[data-page="train"] .shell{height:auto;max-height:none}
 body[data-page="train"] .training-card{display:block;overflow:visible}
}
/* Trade page: zero unnecessary vertical scrolling on desktop. On small
   viewports the page can scroll rather than clip actions or key figures. */
body[data-page="trade"] .section-intro{display:none!important}
body[data-page="trade"] footer{display:none!important}
body[data-page="api"] .layout,
body[data-page="api"] .training-card,
body[data-page="api"] .history-view,
body[data-page="api"] footer{display:none!important}
body[data-page="api"] .section-intro{display:none!important}
@media(min-width:1101px) and (min-height:761px){
 body[data-page="trade"]{height:100dvh;overflow:hidden}
 body[data-page="trade"] .shell{display:flex;flex-direction:column;height:100dvh;min-height:0;
   max-height:100dvh;padding-bottom:13px}
 body[data-page="trade"] .site-header{flex:none;padding:13px 0}
 body[data-page="trade"] .layout{flex:1;min-height:0;gap:16px}
 body[data-page="trade"] .forecast{min-height:0;height:100%;padding:18px 22px 14px;overflow-y:auto;scrollbar-width:thin}
 body[data-page="trade"] .context{min-height:0;overflow:hidden}
 body[data-page="trade"] .context>.manual-trade{min-height:0;height:100%;overflow-y:auto;scrollbar-width:thin}
 body[data-page="trade"] .forecast .round-price-hero{margin-bottom:9px}
 body[data-page="trade"] .forecast .hero-price-grid{padding:12px 16px 10px}
 body[data-page="trade"] .forecast .hero-price-half+.hero-price-half{padding-left:14px;margin-left:12px}
 body[data-page="trade"] .forecast .hero-price-number{font-size:clamp(23px,4.6cqw,46px);margin:7px 0 3px}
 body[data-page="trade"] .forecast .hero-change{font-size:clamp(12px,2.8cqw,18px)}
 body[data-page="trade"] .forecast .hero-meta{font-size:10px}
 body[data-page="trade"] .forecast .hero-clock-panel{padding:10px 15px;margin:3px}
 body[data-page="trade"] .forecast .hero-clock-number{font-size:clamp(25px,5cqw,43px)}
 body[data-page="trade"] .forecast .hero-lock-time{font-size:clamp(14px,2.7cqw,22px)}
 body[data-page="trade"] .forecast .lock-banner{margin:12px 0 13px;padding:11px 13px}
 body[data-page="trade"] .forecast .direction{font-size:clamp(42px,4vw,61px);margin:8px 0}
 body[data-page="trade"] .forecast .direction.waiting{font-size:31px;margin:14px 0}
 body[data-page="trade"] .forecast .confidence-row{margin-top:13px}
 body[data-page="trade"] .forecast .confidence-value{font-size:30px}
 body[data-page="trade"] .forecast .progress{margin:10px 0 9px}
 body[data-page="trade"] .forecast .note{min-height:0;font-size:11px;line-height:1.5}
 body[data-page="trade"] .forecast .record-note{margin-top:13px;padding:10px 12px}
 body[data-page="trade"] .forecast details{margin-top:10px}
 body[data-page="trade"] .manual-trade .mt-top{height:54px}
 body[data-page="trade"] .manual-trade .mt-tab{padding:17px 0}
 body[data-page="trade"] .manual-trade .mt-main{padding:17px 19px}
 body[data-page="trade"] .manual-trade .mt-title{margin-bottom:12px}
 body[data-page="trade"] .manual-trade .mt-pills{margin-bottom:12px}
 body[data-page="trade"] .manual-trade .mt-inputbox{height:49px;margin:12px 0 8px}
 body[data-page="trade"] .manual-trade .mt-sub{margin-bottom:13px}
 body[data-page="trade"] .manual-trade .mt-rows{gap:10px;margin-bottom:15px}
}
@media(max-height:760px){
 body[data-page="trade"]{height:auto;overflow-y:auto}
 body[data-page="trade"] .shell{height:auto;max-height:none}
 body[data-page="trade"] .layout{height:auto;min-height:0}
}
@media(max-width:1100px){
 body[data-page="trade"]{overflow-y:auto}
 body[data-page="trade"] .layout{height:auto}
}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{scroll-behavior:auto!important;transition:none!important;animation:none!important}}
"""


# Decorative-only motion. The background image remains an optional local asset.
# No JavaScript timers, remote assets or trading/data paths are involved.
# Shared native dropdown: one navigation surface, no JS state or browser storage.
MARKET_SELECTOR_STYLE = r"""
.venue-market-pickers{display:flex;align-items:center;gap:8px;position:relative;z-index:65;min-width:0;width:max-content;max-width:100%}
.venue-market-pickers .market-picker{min-width:0;max-width:none;margin:0}
.venue-market-pickers .market-picker summary{gap:7px;padding:8px 10px}
.venue-market-pickers .market-picker-copy{min-width:0}
.venue-market-pickers .market-picker-current{white-space:nowrap}
.venue-market-pickers .market-picker-symbol{width:31px;height:31px}
.venue-market-pickers .market-picker-menu{min-width:150px}
.venue-market-pickers [data-exchange-selected]{width:166px;flex:none}
.venue-market-pickers [data-market-selected]{width:122px;flex:none;align-self:flex-end}
.venue-market-pickers [data-market-selected] summary{padding:6px 8px;gap:5px}
.venue-market-pickers [data-market-selected] .market-picker-symbol{width:22px;height:22px;font-size:13px}
.venue-market-pickers [data-market-selected] .market-picker-label{font-size:8px;letter-spacing:1px}
.venue-market-pickers [data-market-selected] .market-picker-current{font-size:12px}
@media(max-width:650px){.venue-market-pickers [data-exchange-selected]{width:124px}
.venue-market-pickers [data-market-selected]{width:98px}}
@media(max-width:1450px){.site-header{grid-template-columns:minmax(0,1fr) auto;row-gap:10px}
.site-header>.site-nav{grid-column:1/-1;grid-row:2;justify-self:center}
.site-header>.header-right{grid-column:2;grid-row:1}}
@media(max-width:650px){.venue-market-pickers{gap:5px}.venue-market-pickers .market-picker summary{padding:6px;gap:5px}
.venue-market-pickers .market-picker-symbol{display:none}.venue-market-pickers .market-picker-current{font-size:12px}}
.market-picker{position:relative;z-index:60;width:max-content;max-width:100%;min-width:178px}
.market-picker summary{cursor:pointer;list-style:none;display:flex;align-items:center;gap:12px;
 padding:9px 13px;border:1px solid rgba(51,212,166,.42);border-radius:13px;
 background:linear-gradient(145deg,rgba(5,33,35,.95),rgba(4,20,29,.95));
 color:#ecfff8;box-shadow:0 9px 25px #0005,0 0 17px #15dba214}
.market-picker summary::-webkit-details-marker{display:none}
.market-picker summary::marker{content:""}
.market-picker summary:hover,.market-picker[open] summary{border-color:#42e6b6;box-shadow:0 0 20px #20e5b52a}
.market-picker summary:focus-visible,.market-picker-menu a:focus-visible{outline:2px solid var(--mint);outline-offset:3px}
.market-picker-symbol{display:grid;place-items:center;width:35px;height:35px;flex:none;
 border-radius:10px;background:linear-gradient(145deg,#26d6a7,#79d9c9);
 color:#06342a;font-size:17px;font-weight:900}
.market-picker-copy{display:grid;gap:2px;min-width:70px}
.market-picker-label{font-size:9px;letter-spacing:1.7px;font-weight:800;color:#8eb2ae}
.market-picker-current{font-size:14px;letter-spacing:.2px;font-weight:800}
.market-picker-chevron{font-size:12px;color:#7be7c8;margin-left:auto}
.market-picker[open] .market-picker-chevron{transform:rotate(180deg)}
.market-picker-menu{position:absolute;left:0;top:calc(100% + 8px);width:100%;min-width:192px;
 display:grid;gap:4px;padding:7px;border:1px solid rgba(50,215,167,.47);border-radius:13px;
 background:#07191e;box-shadow:0 18px 45px #000c,0 0 20px #13d9a21c}
.market-picker-menu a{display:flex;align-items:center;gap:9px;padding:11px 12px;border-radius:9px;
 color:#cce5df;text-decoration:none;font-size:13px;font-weight:750}
.market-picker-menu a:hover,.market-picker-menu a[aria-current="true"]{
 background:rgba(26,105,82,.43);color:#85f1cf}
.market-picker-menu a[aria-current="true"]::after{content:"✓";margin-left:auto}
body[data-market="gold"] .market-picker-symbol{background:linear-gradient(135deg,#f9d380,#bd8d43);
 color:#30200b}
body[data-market="gold"] .market-picker summary{border-color:rgba(238,189,102,.51)}
body[data-market="gold"] .market-picker-menu a:hover,
body[data-market="gold"] .market-picker-menu a[aria-current="true"]{
 background:rgba(150,111,50,.29);color:#ffdb95}
@media(max-width:700px){
 .market-picker{min-width:0}.market-picker summary{padding:7px 9px;gap:7px}
 .market-picker-symbol{width:31px;height:31px;font-size:15px}
 .market-picker-current{font-size:12px}.market-picker-label{font-size:8px}
 .market-picker-menu{min-width:170px}
}

/* Flat, crisp vector marks; no nested badges or Arctic outlines. */
html body .venue-market-pickers .market-picker-symbol[class*="picker-icon-"]{
 background:transparent!important;color:inherit!important;box-shadow:none!important;
 border:0!important;outline:0!important;border-radius:0!important;padding:0!important;
 overflow:visible;display:grid;place-items:center;flex:none}
html body .venue-market-pickers .market-picker-symbol svg{
 display:block;width:100%;height:100%;max-width:100%;max-height:100%;
 border:0!important;outline:0!important;box-shadow:none!important;background:none!important}
html body .venue-market-pickers summary .market-picker-symbol{width:30px;height:30px}
html body .venue-market-pickers [data-market-selected] summary .market-picker-symbol{width:22px;height:22px}
html body .venue-market-pickers .market-picker-menu .market-picker-symbol{width:21px;height:21px}
html body .venue-market-pickers .picker-icon-bitcoin{aspect-ratio:1/1;flex-shrink:0;overflow:visible}
html body .venue-market-pickers .picker-icon-bitcoin svg{aspect-ratio:1/1;overflow:visible;flex-shrink:0}
html body .venue-market-pickers .market-picker-menu a{gap:9px}
html body .venue-market-pickers .market-picker-menu a[aria-current="true"]{background:#ffffff0c;color:#fff}
html body .venue-market-pickers .market-picker-menu a[aria-current="true"]::after{color:#9eb1c7}
@media(max-width:650px){html body .venue-market-pickers summary .market-picker-symbol{display:none}}
/* Fit the complete desktop header in one row; preserve every original mark. */
@media(min-width:1050px){
 html body .site-header:has(>.venue-market-pickers){grid-template-columns:max-content minmax(0,1fr) max-content;align-items:center;gap:12px;row-gap:0;padding-block:12px}
 html body .site-header>.venue-market-pickers{grid-column:1;grid-row:1;align-items:center;gap:8px;flex-wrap:nowrap}
 html body .site-header>.site-nav{grid-column:2;grid-row:1;justify-self:center;width:max-content;max-width:100%;gap:3px;padding:4px;align-items:center}
 html body .site-header>.site-nav .site-nav-link{min-width:0;padding:10px 14px;white-space:nowrap}
 html body .site-header>.header-right{grid-column:3;grid-row:1;justify-self:end;gap:7px}
 html body .venue-market-pickers [data-exchange-selected]{width:148px}
 html body .venue-market-pickers [data-market-selected]{width:118px;align-self:center}
 html body .venue-market-pickers .predictor-picker{width:128px;align-self:center}
 html body .venue-market-pickers .market-picker summary{height:44px;padding:6px 8px;gap:6px}
 html body .venue-market-pickers summary .market-picker-symbol{width:24px;height:24px}
 html body .venue-market-pickers [data-market-selected] summary .market-picker-symbol{width:24px;height:24px}
 html body .venue-market-pickers .predictor-picker summary .market-picker-symbol{width:24px;height:24px}
}
@media(min-width:1050px) and (max-width:1199px){
 html body .site-header:has(>.venue-market-pickers){gap:8px}
 html body .site-header>.site-nav .site-nav-link{padding-inline:9px;font-size:11px}
 html body .site-header>.header-right{gap:5px;font-size:10px}
 html body .site-header>.header-right .chip{font-size:9px;padding-inline:6px}
 html body .venue-market-pickers{gap:5px}
 html body .venue-market-pickers [data-exchange-selected]{width:133px}
 html body .venue-market-pickers [data-market-selected]{width:105px}
 html body .venue-market-pickers .predictor-picker{width:117px}
}

"""


# Local vector assets: no third-party requests, fonts, or browser downloads.
# Exchange marks reference https://kalshi.com/brandkit and https://polymarket.com/brand.
# Kalshi selector uses a custom non-official exchange emblem; no wordmark is cropped.
_PICKER_ICONS = {
    "kalshi": '<svg viewBox="0 0 32 32" aria-hidden="true" focusable="false"><path d="M5 24V8h4v16Z" fill="#00DD94"/><path d="M11 16 22 5h6L17 16l11 11h-6Z" fill="#00DD94"/><path d="M19 16l7-7v14Z" fill="#00DD94" opacity=".35"/></svg>',
    "polymarket": '<svg viewBox="0 0 32 32" aria-hidden="true" focusable="false"><path d="M7.8 11 24 6.2v19.6L7.8 21ZM7.8 11 24 16 7.8 21" fill="none" stroke="#6B8BFF" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    "bitcoin": '<svg viewBox="-2 -2 36 36" preserveAspectRatio="xMidYMid meet" aria-hidden="true" focusable="false"><circle cx="16" cy="16" r="16" fill="#F7931A"/><g transform="rotate(14 16 16)" stroke="#fff" stroke-width="2.1" fill="none" stroke-linecap="square" stroke-linejoin="round"><path d="M10.2 9.7h8.3a3.2 3.2 0 0 1 0 6.4h-5.4m0-6.4v12.7m0-6.3h6.4a3.2 3.2 0 0 1 0 6.4h-9.3M14 6.5v3m4.4-3v3M14 22.5v3m4.4-3v3"/></g></svg>',
    "gold": '<svg viewBox="0 0 32 32" aria-hidden="true" focusable="false"><path d="m10 6 12 0 3 8H7Z" fill="#F8D57D"/><path d="m4 17 11 0 3 9H1Z" fill="#D5A64A"/><path d="m19 17 9 0 3 9H16Z" fill="#F6C761"/><path d="M10 6 7 14h18M4 17l-3 9h17M19 17l-3 9h15" fill="none" stroke="#FFE7A8" stroke-width=".8" stroke-linejoin="round"/></svg>',
    "weather": '<svg viewBox="0 0 32 32" aria-hidden="true" focusable="false"><g stroke="#F9C65F" stroke-width="1.7" stroke-linecap="round"><path d="M12 2v3M3 6l2 2M1 13h3M21 6l-2 2"/><circle cx="12" cy="13" r="6.2" fill="#F9C65F" stroke="none"/></g><path d="M10 27a5.8 5.8 0 1 1 .3-11.5 8.2 8.2 0 0 1 15.3 2.1A4.8 4.8 0 0 1 26 27Z" fill="#D9EEFC" stroke="#87BFE7" stroke-width="1"/></svg>',
}


def _picker_icon(key: str) -> str:
    return f'<span class="market-picker-symbol picker-icon-{key}" aria-hidden="true">{_PICKER_ICONS[key]}</span>'


def render_market_selector(market: str) -> str:
    """Independent exchange and market controls, scoped to implemented routes."""
    venues = {
        "kalshi": ("Kalshi", "K", "/trade"),
        "polymarket": ("Polymarket", "P", "/polymarket"),
    }
    kalshi_markets = {
        "bitcoin": ("Bitcoin", "₿", "/trade"),
        "gold": ("Gold", "Au", "/gold"),
        "weather": ("Weather", "☁", "/weather"),
    }
    exchange = "polymarket" if market == "polymarket" else "kalshi"
    selected = "bitcoin" if exchange == "polymarket" else market
    markets = {"bitcoin": ("Bitcoin", "₿", "/polymarket")} if exchange == "polymarket" else kalshi_markets
    if selected not in markets:
        raise ValueError("Unrecognized KalshiEdge market")

    def picker(label, key, options):
        title, mark, _ = options[key]
        attr = "data-exchange-selected" if label == "EXCHANGE" else "data-market-selected"
        links = "".join(
            f'<a href="{url}"' + (' aria-current="true"' if k == key else '') + f'>{_picker_icon(k)}<span>{name}</span></a>'
            for k, (name, _, url) in options.items()
        )
        return (
            f'<details class="market-picker" {attr}="{key}">'
            f'<summary aria-label="{label.title()} selector, currently {title}">'
            + _picker_icon(key)
            + f'<span class="market-picker-copy"><span class="market-picker-label">{label}</span>'
            f'<span class="market-picker-current">{title}</span></span>'
            '<span class="market-picker-chevron" aria-hidden="true">⌄</span></summary>'
            f'<div class="market-picker-menu" role="group" aria-label="Available {label.lower()} options">'
            + links + '</div></details>'
        )

    return ('<div class="venue-market-pickers">' + picker("EXCHANGE", exchange, venues)
            + picker("MARKET", selected, markets) + '</div>')


NAV = """<nav class="site-nav" aria-label="Primary navigation">
 <a class="site-nav-link" href="/trade">Trade</a>
 <a class="site-nav-link" href="/train">Train</a>
 <a class="site-nav-link" href="/history">History</a>
 <a class="site-nav-link" href="/api">API</a>
</nav>"""

PAGE_META = {
    "trade": ("TRADE / LIVE MARKETS", "Bitcoin, in real time.",
              "One live round forecast. One manual order panel. Every decision stays yours."),
    "train": ("TRAIN / ADAPTIVE LEARNING", "Built to keep learning.",
              "Review model readiness, learning cycles and controlled manual training."),
    "history": ("HISTORY / VERIFIED PERFORMANCE", "Every call. On the record.",
                "Explore saved final forecasts and settlement-verified performance."),
    "api": ("ACCOUNT / CONNECTION", "Secure API setup.",
            "Encrypted local Kalshi API credentials."),
}


def render_site_page(page: str, section: str, *, include_predictor: bool = True) -> str:
    """Present Trade / Train / History as real local routes, preserving API IDs."""
    if section not in PAGE_META:
        raise ValueError("Unknown page route")
    checks = (
        '<body>', '</style>', '<header>', '</header>',
        '<div class="section-intro">', '<section aria-label="Final Forecast history">',
        'id="manual-trade"', 'id="train-now"', 'id="history-rows"',
        '<span class="chip">MANUAL TRADING</span>',
        'refreshLive();refreshHistory();refreshTraining();',
        'setInterval(refreshLive,750);setInterval(refreshHistory,5000);setInterval(refreshTraining,5000);setInterval(clock,250);',
        '<script>\n(function(){\n const byId=id=>document.getElementById(id);',
    )
    if any(page.count(value) != 1 for value in checks):
        raise ValueError("Dashboard structure changed: cannot safely route pages")
    if section == "train":
        base_helpers = ('function saveTrainingSnapshot(info){}\n'
                        'function restoreTrainingSnapshot(){return false;}\n')
        if page.count(base_helpers) != 1:
            raise ValueError("Train cache hook missing from dashboard")
        page = page.replace(base_helpers, TRAIN_STATUS_SESSION_HELPERS, 1)
    page = page.replace('</style>', STYLE + MOTION_STYLE + MARKET_SELECTOR_STYLE + cheap_reversal_ui.STYLE + '\n</style>', 1)
    page = page.replace('<body>', f'<body data-page="{section}">\n' + MOTION_MARKUP, 1)
    page = page.replace('<header>', '<header class="site-header">', 1)
    old_brand = "<div class=\"identity\"><div class=\"mark\" aria-hidden=\"true\">K</div><div><div class=\"name\">KALSHIEDGE</div><div class=\"tag\">BTC · 15-MINUTE RESEARCH</div></div></div>"
    if page.count(old_brand) != 1:
        raise ValueError("Dashboard brand changed: cannot safely insert market selector")
    picker = render_market_selector("bitcoin")
    if include_predictor:
        picker = picker[:-6] + cheap_reversal_ui.SELECTOR + "</div>"
    page = page.replace(old_brand, picker, 1)
    # The AutoTrader UI is intentionally not installed on this page. Remove the
    # old launcher too, while preserving the signed order and train endpoints.
    old_link = '<a href="http://127.0.0.1:8898/" title="Open local paper-only AutoTrader (start it separately)">AutoTrader (paper)</a>'
    if page.count(old_link) != 1:
        raise ValueError("AutoTrader header link not found")
    page = page.replace(old_link, '', 1)
    # Insert the three route links between brand and feed status.
    page = page.replace('<div class="header-right">', NAV + '\n <div class="header-right">', 1)
    page = page.replace('<span class="chip">MANUAL TRADING</span>',
                        '<span class="chip">LIVE ACCOUNT</span>', 1)
    eyebrow, heading, sub = PAGE_META[section]
    original_intro = ('<div class="section-intro"><div class="eyebrow">LIVE PREDICTION ENGINE</div>'
                      '<h1>Bitcoin market outlook</h1>\n'
                      '<p class="subtitle">Live model estimates, one immutable final forecast per market, '
                      'and settlement-verified history. User-initiated real orders; no automatic trades.</p></div>')
    if page.count(original_intro) != 1:
        raise ValueError("Intro layout changed; refusing incomplete redesign")
    new_intro = (f'<div class="section-intro"><div class="eyebrow">{eyebrow}</div>'
                 f'<h1>{heading}</h1><p class="subtitle">{sub}</p></div>')
    page = page.replace(original_intro, new_intro, 1)
    page = page.replace('<section aria-label="Final Forecast history">',
                        '<section class="history-view" aria-label="Final Forecast history">', 1)
    label = "API" if section == "api" else section.title()
    page = page.replace('<title>KalshiEdge — Live Forecast &amp; History</title>',
                        f'<title>KalshiEdge · {label}</title>', 1)
    # Show the real controls/results immediately; these top-of-page marketing
    # intros duplicate information already supplied by the navigation and cards.
    # API onboarding retains its distinct heading and explanation.
    if section in ("trade", "train", "history"):
        page = page.replace(new_intro, "", 1)
    if section == "history":
        # Preserve the live history-status element, which the JS updates,
        # while removing the second redundant title/description block.
        redundant_history_heading = (
            '<div class="history-header"><div><div class="eyebrow">'
            'VERIFIED PERFORMANCE</div><h2>Final forecast history</h2>'
            '<p class="subtitle">Official Kalshi settlements only · '
            'Accuracy = correct ÷ (correct + incorrect)</p></div>'
            '<span id="history-status" class="subtitle">Loading history…</span></div>'
        )
        if page.count(redundant_history_heading) != 1:
            raise ValueError("History header structure changed: refusing partial removal")
        page = page.replace(
            redundant_history_heading,
            '<div class="history-header">'
            '<span id="history-status" class="subtitle">Loading history…</span>'
            '</div>',
            1,
        )
    # Only one route is active. The links use real URLs, not in-page fake tabs.
    active = f'<a class="site-nav-link" href="/{section}">{label}</a>'
    page = page.replace(active,
                        f'<a class="site-nav-link is-active" href="/{section}" aria-current="page">{label}</a>', 1)
    # Replace the legacy read-only disclaimer with route-accurate copy.
    footer_start = '<footer>Read-only research tool.'
    footer_end = '</footer>'
    start = page.find(footer_start)
    end = page.find(footer_end, start)
    if start < 0 or end < 0:
        raise ValueError("Legacy footer not found")
    disclaimers = {
        "trade": "Trading is manual and uses real money. Prices, fees and displayed payouts can change until the exchange confirms your fill.",
        "train": "Models train only when requested. Promotions require the existing independent evaluation checks.",
        "history": "Accuracy includes settled correct and incorrect directional forecasts only. Pending and SKIP results are excluded.",
        "api": "Keys are encrypted locally with Windows DPAPI. Do not share your private key.",
    }
    page = page[:start] + '<footer>' + disclaimers[section] + footer_end + page[end + len(footer_end):]
    # Background GETs for inactive views needlessly waste API budget.
    old_poll = ('refreshLive();refreshHistory();refreshTraining();\n'
                'setInterval(refreshLive,750);setInterval(refreshHistory,5000);'
                'setInterval(refreshTraining,5000);setInterval(clock,250);')
    new_poll = ('const sitePage=document.body.dataset.page;\n'
                ' if(sitePage==="trade"){refreshLive();setInterval(refreshLive,500);setInterval(clock,250);}\n'
                ' if(sitePage==="train"){refreshLive();restoreTrainingSnapshot();refreshTraining();setInterval(refreshLive,5000);setInterval(refreshTraining,5000);setInterval(refreshTrainingProgress,250);}\n'
                ' if(sitePage==="history"){refreshLive();refreshHistory();setInterval(refreshLive,5000);setInterval(refreshHistory,5000);}')
    if page.count(old_poll) != 1:
        raise ValueError("Refresh loops changed")
    page = page.replace(old_poll, new_poll, 1)
    # The order card should never initialize account polling on Train/History.
    page = page.replace(
        '<script>\n(function(){\n const byId=id=>document.getElementById(id);',
        '<script>\n(function(){\n if(document.body.dataset.page !== "trade")return;\n const byId=id=>document.getElementById(id);',
        1,
    )
    if section == "trade" and include_predictor:
        marker = '<div class="direction waiting" id="direction">'
        if page.count(marker) != 1 or page.count("function renderLive(data){") != 1 or page.count("function invalidateLiveForecast(reason){") != 1:
            raise ValueError("Cannot safely insert reversal view")
        page = page.replace(marker, cheap_reversal_ui.PANEL + marker, 1)
        page = page.replace("function renderLive(data){",
                            cheap_reversal_ui.RENDER + "\nfunction renderLive(data){\n renderCheapReversal(data);", 1)
        page = page.replace("function invalidateLiveForecast(reason){",
                            "function invalidateLiveForecast(reason){\n renderCheapReversal({status:'DEGRADED'});", 1)
    page = page.replace('</body>', (cheap_reversal_ui.SCRIPT if section == 'trade' and include_predictor else '') + MOTION_SCRIPT + '\n</body>', 1)
    return page
