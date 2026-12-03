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
  syncTone();syncAccent();
 }catch(_){detach();}
}
frame.addEventListener("load",attach);
new MutationObserver(syncAccent).observe(root,{attributes:true,attributeFilter:["data-ke-accent"]});
window.addEventListener("pagehide",detach);
window.addEventListener("pageshow",attach);
attach();
})();
</script>"""


def render_workspace(initial):
    if initial not in ("/trade", "/api"):
        raise ValueError("Invalid local workspace start")
    page = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>KalshiEdge</title>
<style>
html,body{width:100%;height:100%;overflow:hidden;margin:0}
#ke-panel{position:fixed;inset:0;width:100%;height:100%;border:0;z-index:1;background:transparent}
</style></head><body data-page="workspace" data-ke-workspace="true">
<span id="direction" hidden>NEUTRAL</span>
<iframe id="ke-panel" title="KalshiEdge dashboard" src=\"""" + initial + """"></iframe>
""" + WORKSPACE_SCRIPT + "</body></html>"
    return apply_arctic_theme(page)
