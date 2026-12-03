"""Local, pinned Three.js scene loader; the legacy engine remains available."""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
from functools import lru_cache
from pathlib import Path

VENDOR_REVISION = "180"
_ASSETS = Path(__file__).with_name("pbr_assets")
# Git blob IDs from the upstream r180 release (including its MIT license).
_VENDOR = {
    "three.core.min.js": "70c40977daa0f6e1e312c6b58e9bfe49cb5a87a4",
    "three.module.min.js": "20d3c112761a519c7780a5ccc9f72a40937fa83b",
    "Reflector.js": "19b96b1f7dc424861bf41e32f3a4e08d3b333ead",
    "LICENSE": "cf781430404b0ae0ba7d8dea3457a3515dd7c9b9",
}


def vendor_verified() -> bool:
    try:
        for name, expected in _VENDOR.items():
            # Git's Windows text checkout may convert LF to CRLF.
            # Verify canonical Git blob bytes; no other modification is accepted.
            raw = (_ASSETS / name).read_bytes().replace(b"\r\n", b"\n")
            actual = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()
            if actual != expected:
                return False
        return True
    except OSError:
        return False


@lru_cache(maxsize=1)
def scene_bundle() -> dict[str, str]:
    if not vendor_verified():
        return {}
    try:
        return {
            name: base64.b64encode(gzip.compress((_ASSETS / name).read_bytes(), mtime=0)).decode("ascii")
            for name in ("three.core.min.js", "three.module.min.js", "Reflector.js", "scene.js")
        }
    except OSError:
        return {}


DASHBOARD_CSP = ("default-src 'none'; style-src 'unsafe-inline'; "
                 "script-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self'")
_ASSET_ROUTES = {"/assets/ke-pbr/" + name: name for name in
                 ("three.core.min.js", "three.module.min.js", "Reflector.js", "scene.js")}


@lru_cache(maxsize=4)
def renderer_asset(path: str) -> bytes | None:
    """Serve only verified, bundled renderer modules; no arbitrary file paths."""
    name = _ASSET_ROUTES.get(path)
    if name is None or not vendor_verified():
        return None
    try:
        data = (_ASSETS / name).read_bytes()
        if name == "Reflector.js":
            data = data.replace(b"from 'three'", b'from "./three.module.min.js"')
        return data
    except OSError:
        return None


def wrap_scene(legacy: str) -> str:
    """Keep a single script tag, with a local-only module loader and fail-safe fallback."""
    assets = scene_bundle()
    original = legacy.removeprefix("<script>").removesuffix("</script>")
    prefix = "<script>\n" + _STATUS + "\nfunction keLegacyStart(){\n" + original + "\n}\n" + _STARTUP
    if not assets:
        return prefix + (
            'document.documentElement.setAttribute("data-ke-pbr-fallback",'
            '"asset verification or read failed");keStartLegacy();</script>'
        )
    return prefix + _LOADER + "</script>"


_STATUS = r"""
(function(){
 const root=document.documentElement,el=document.getElementById("ke-ice-renderer-status");
 if(!el)return;
 function update(){
  const mode=root.getAttribute("data-ke-renderer")||"initializing";
  const error=root.getAttribute("data-ke-pbr-fallback");
  const label=mode==="three-pbr-r180"?"PBR V28 · Three.js":mode==="pbr-loading"?"PBR · loading":mode==="webgl-3d"?"Legacy WebGL":mode==="software-3d"?"Software renderer":mode;
  el.textContent=label+(error?" · fallback: "+error:"");
  el.hidden=false;
 }
 new MutationObserver(update).observe(root,{attributes:true,attributeFilter:["data-ke-renderer","data-ke-pbr-fallback"]});
 update();
})();
"""

_STARTUP = r"""
function keStartupPaint(){
 if(document.body.dataset.keWorkspace!=="true")return Promise.resolve();
 return new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
}
async function keStartLegacy(){
 const root=document.documentElement;
 root.setAttribute("data-ke-stage","legacy-building");
 root.removeAttribute("data-ke-frame");
 await keStartupPaint();
 keLegacyStart();
}
"""

_LOADER = r"""
(async function keLaunchPbr(){
 const q=new URLSearchParams(location.search),status=document.documentElement;
 if(q.get("renderer")==="legacy"){keStartLegacy();return;}
 const canvas=document.getElementById("ke-ice-canvas");if(!canvas)return;
 let fallenBack=false;
 function fallback(error){
  if(fallenBack)return;fallenBack=true;
  console.warn("KalshiEdge PBR unavailable; using legacy renderer",error);
  const replacement=canvas.cloneNode(false);replacement.classList.remove("ke-ready");canvas.replaceWith(replacement);
  status.setAttribute("data-ke-pbr-fallback",String(error?.message||error).slice(0,160));keStartLegacy();
 }
 try{
  status.setAttribute("data-ke-renderer","pbr-loading");
  status.setAttribute("data-ke-stage","modules");
  await keStartupPaint();
  const [T,R,S]=await Promise.all([
    import("/assets/ke-pbr/three.module.min.js"),
    import("/assets/ke-pbr/Reflector.js"),
    import("/assets/ke-pbr/scene.js")
  ]);
  if(T.REVISION!=="180")throw Error("Unexpected Three.js revision");
  status.setAttribute("data-ke-stage","scene-building");
  await keStartupPaint();
  S.startScene(T,R.Reflector,canvas,fallback);
 }catch(error){fallback(error);}

})();
"""
