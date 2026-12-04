"""Persistent local 3D workspace: one renderer, ordinary isolated page lifecycles."""
from __future__ import annotations

import re
from .arctic_theme import ARCTIC_WORLD, ARCTIC_SCRIPT, apply_arctic_theme
from .pbr_theme import wrap_scene

WORKSPACE_CSP_SUFFIX = "; frame-src 'self'; frame-ancestors 'self'"
PANEL_CSP_SUFFIX = "; frame-ancestors 'self'"

PANEL_STYLE = """
<style id="ke-panel-style">
html,html body{background:transparent!important;background-image:none!important}
html body::before,html body::after{content:none!important}
@view-transition{navigation:none}
</style>
"""

def is_workspace_panel(headers, port):
    return (headers.get("Host") == f"127.0.0.1:{port}"
            and headers.get("Sec-Fetch-Dest") == "iframe"
            and headers.get("Sec-Fetch-Site") == "same-origin")


def render_panel(page):
    """Retain the exact UI and scripts, but never instantiate its 3D renderer."""
    scene = wrap_scene(ARCTIC_SCRIPT)
    if page.count(ARCTIC_WORLD) != 1 or page.count(scene) != 1:
        raise ValueError("Expected exactly one decorated scene")
    page = page.replace(ARCTIC_WORLD, "", 1).replace(scene, "", 1)
    page = re.sub(r"<body\b[^>]*>", lambda m: m.group(0)[:-1] + ' data-ke-panel="true">', page, count=1, flags=re.I)
    return page.replace("</head>", PANEL_STYLE + "</head>", 1)


WORKSPACE_SCRIPT = r"""<script>
(function(){
"use strict";
const frame=document.getElementById("ke-panel");
const direction=document.getElementById("direction");
const root=document.documentElement;
let panelObserver=null, attached=null, pointerQueued=false, lastPointer=null;
const startup=document.getElementById("ke-startup");
const stageLabel=document.getElementById("ke-startup-stage");
const detailLabel=document.getElementById("ke-startup-detail");
const elapsedLabel=document.getElementById("ke-startup-elapsed");
const retry=document.getElementById("ke-startup-retry");
const startedAt=performance.now();
let revealed=false, revealQueued=false, startupTimer=null, startupObserver=null;
root.dataset.keStartup="loading";
const stages={
 "modules":"Loading local Three.js modules",
 "scene-building":"Building geometry, materials and lighting",
 "first-frame":"Rendering the first complete frame",
 "legacy-building":"Initializing fallback WebGL renderer",
 "software-building":"Initializing software fallback"
};
function engineReady(){
 const canvas=document.getElementById("ke-ice-canvas");
 return ["three-pbr-r180","webgl-3d","software-3d"].includes(root.dataset.keRenderer)
   && Number(root.dataset.keFrame)>0 && canvas && canvas.classList.contains("ke-ready");
}
function panelReady(){return !!attached && attached===frame.contentDocument && attached.readyState==="complete";}
function syncStartup(){
 if(revealed)return;
 const elapsed=Math.floor((performance.now()-startedAt)/1000);
 elapsedLabel.textContent=elapsed+"s";
 const mode=root.dataset.keRenderer||"initializing", stage=root.dataset.keStage||"";
 const rendered=engineReady(), panel=panelReady();
 if(mode==="unavailable"){
  stageLabel.textContent="3D renderer unavailable";
  detailLabel.textContent="The renderer could not initialize. Retry to load the workspace.";
  retry.hidden=false;
  return;
 }
 stageLabel.textContent=rendered?(panel?"Opening workspace":"Loading dashboard interface"):(stages[stage]||"Preparing graphics engine");
 detailLabel.textContent=rendered?(mode==="three-pbr-r180"?"Three.js scene ready":"Fallback renderer ready"):(root.dataset.kePbrFallback?"Primary renderer failed; starting fallback.":"Waiting for a verified rendered frame.");
 retry.hidden=elapsed<30;
 if(elapsed>=30&&!(rendered&&panel))detailLabel.textContent+=" Startup is taking longer than expected.";
 if(!rendered||!panel||revealQueued)return;
 revealQueued=true;
 requestAnimationFrame(()=>requestAnimationFrame(()=>{
  revealQueued=false;
  if(revealed||!engineReady()||!panelReady())return;
  revealed=true;root.dataset.keStartup="ready";
  frame.removeAttribute("inert");frame.removeAttribute("aria-hidden");
  startup.hidden=true;
  clearInterval(startupTimer);startupObserver.disconnect();
 }));
}
retry.addEventListener("click",()=>location.reload());
function syncAccent(){
 const rgb=root.style.getPropertyValue("--ke-rgb");
 if(!attached||!rgb)return;
 try{if(attached.documentElement.style.getPropertyValue("--ke-rgb")!==rgb)
  attached.documentElement.style.setProperty("--ke-rgb",rgb);}catch(_){}
}
function detach(){
 panelObserver?.disconnect();panelObserver=null;
 if(attached){try{attached.removeEventListener("pointermove",relayPointer);}catch(_){}}
 attached=null;direction.textContent="NEUTRAL";
 document.body.dataset.page="workspace";
}
function relayPointer(e){
 lastPointer={clientX:e.clientX,clientY:e.clientY};
 if(pointerQueued)return;
 pointerQueued=true;
 requestAnimationFrame(()=>{pointerQueued=false;if(lastPointer)window.dispatchEvent(new PointerEvent("pointermove",lastPointer));});
}
function syncTone(){
 try{
  if(!attached)return;
  const page=attached.body?.dataset.page||"";
  const tone=page==="trade"?attached.getElementById("direction")?.textContent.trim().toUpperCase():"";
  document.body.dataset.page=page==="trade"?"trade":"workspace";
  const next=tone==="UP"||tone==="DOWN"?tone:"NEUTRAL";
  if(direction.textContent!==next)direction.textContent=next;
 }catch(_){direction.textContent="NEUTRAL";}
}
function attach(){
 detach();
 try{
  const doc=frame.contentDocument;
  if(!doc||doc.body?.dataset.kePanel!=="true")return;
  attached=doc;
  doc.addEventListener("pointermove",relayPointer,{passive:true});
  const source=doc.getElementById("direction");
  if(source){panelObserver=new MutationObserver(syncTone);panelObserver.observe(source,{childList:true,subtree:true,characterData:true});}
  doc.defaultView.addEventListener("pagehide",()=>{if(attached===doc)detach();},{once:true});
  syncTone();syncAccent();syncStartup();
 }catch(_){detach();}
}
frame.addEventListener("load",attach);
new MutationObserver(syncAccent).observe(root,{attributes:true,attributeFilter:["data-ke-accent"]});
window.addEventListener("pagehide",detach);
window.addEventListener("pageshow",attach);
startupObserver=new MutationObserver(syncStartup);
startupObserver.observe(root,{attributes:true,attributeFilter:["data-ke-stage","data-ke-renderer","data-ke-pbr-fallback"]});
startupTimer=setInterval(syncStartup,250);
attach();syncStartup();
})();
</script>"""


def render_workspace(initial):
    if initial not in ("/trade", "/api"):
        raise ValueError("Invalid local workspace start")
    page = """<!doctype html><html lang="en" data-ke-startup="loading"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>KalshiEdge</title>
<style>
html,body{width:100%;height:100%;overflow:hidden;margin:0}
#ke-panel{position:fixed;inset:0;width:100%;height:100%;border:0;z-index:1;background:transparent}
html:not([data-ke-startup="ready"]) #ke-panel{visibility:hidden;pointer-events:none}
#ke-startup{position:fixed;inset:0;z-index:10001;display:grid;place-items:center;padding:24px;box-sizing:border-box;background:radial-gradient(ellipse at 50% 38%,#172130 0%,#080c13 48%,#040609 100%);color:#ecf1f9;font-family:Segoe UI,system-ui,sans-serif}
#ke-startup[hidden]{display:none}
.ke-startup-card{width:min(460px,100%);display:grid;gap:18px}
.ke-startup-wordmark{font-size:clamp(28px,5vw,40px);font-weight:750;letter-spacing:-.06em}
.ke-startup-kicker{font:11px Consolas,monospace;text-transform:uppercase;letter-spacing:.22em;color:#9caec2}
.ke-startup-line{height:2px;overflow:hidden;background:#354050;border-radius:2px}
.ke-startup-line::after{content:"";display:block;height:100%;width:32%;background:linear-gradient(90deg,transparent,#ecf3ff,transparent);animation:ke-startup-scan 1.5s ease-in-out infinite}
@keyframes ke-startup-scan{0%{transform:translateX(-100%)}100%{transform:translateX(410%)}}
.ke-startup-status{display:flex;align-items:center;justify-content:space-between;gap:14px;color:#e1e9f3;font-size:14px}
#ke-startup-elapsed{font:12px Consolas,monospace;color:#9caec2;white-space:nowrap}
#ke-startup-detail{font-size:12px;color:#9caec2;line-height:1.6;min-height:2.5em}
#ke-startup-retry{justify-self:start;padding:8px 14px;cursor:pointer}
#ke-startup-retry[hidden]{display:none}
@media(prefers-reduced-motion:reduce){.ke-startup-line::after{animation:none;width:100%}}
</style></head><body data-page="workspace" data-ke-workspace="true">
<span id="direction" hidden>NEUTRAL</span>
<section id="ke-startup" aria-label="KalshiEdge startup">
 <div class="ke-startup-card">
  <div class="ke-startup-kicker">KalshiEdge · Liquid Chrome</div>
  <div class="ke-startup-wordmark">Initializing workspace</div>
  <div class="ke-startup-line" role="progressbar" aria-label="Starting graphics engine"></div>
  <div class="ke-startup-status"><span id="ke-startup-stage" role="status" aria-live="polite">Preparing graphics engine</span><span id="ke-startup-elapsed">0s</span></div>
  <div id="ke-startup-detail">Waiting for a verified rendered frame.</div>
  <button id="ke-startup-retry" type="button" hidden>Retry startup</button>
 </div>
</section>
<iframe id="ke-panel" title="KalshiEdge dashboard" inert aria-hidden="true" src=\"""" + initial + """"></iframe>
""" + WORKSPACE_SCRIPT + "</body></html>"
    return apply_arctic_theme(page)
