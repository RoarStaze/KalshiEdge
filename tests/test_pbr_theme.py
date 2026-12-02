from pathlib import Path
from kalshi_edge.bootstrap.arctic_theme import apply_arctic_theme
from kalshi_edge.bootstrap import pbr_theme

def test_pbr_is_default_and_legacy_is_explicit_fallback():
    page = '<html><head></head><body><button id="buy">Buy</button></body></html>'
    result = apply_arctic_theme(page)
    assert result.count('<script>') == 1
    assert 'async function keLaunchPbr' in result
    assert 'renderer")==="legacy"' in result
    assert '<button id="buy">Buy</button>' in result
    assert apply_arctic_theme(result) == result
    assert pbr_theme.scene_bundle()

def test_vendored_renderer_is_pinned_and_local():
    assert pbr_theme.vendor_verified()
    assert pbr_theme.VENDOR_REVISION == "180"
    assert (Path(pbr_theme.__file__).parent / "pbr_assets" / "LICENSE").is_file()


def test_actual_three_geometry_has_finite_normals_and_no_scene_intersections(tmp_path):
    import shutil
    import subprocess
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("Node unavailable")
    assets = Path(pbr_theme.__file__).parent / "pbr_assets"
    shutil.copyfile(assets / "three.core.min.js", tmp_path / "core.mjs")
    shutil.copyfile(assets / "scene.js", tmp_path / "scene.mjs")
    check = tmp_path / "check.mjs"
    check.write_text("""
import * as T from "./core.mjs";
import {makeRibbon,shellPoint} from "./scene.mjs";
const ribbon=makeRibbon(T);
const before=ribbon.geometry.attributes.position.array.slice();
let checked=0;
for(const t of [0,2,5,10,20,40]){
 ribbon.update(t);
 const a=ribbon.geometry.attributes.position.array;
 if(!a.every(Number.isFinite)||!ribbon.geometry.attributes.normal.array.every(Number.isFinite))throw Error("invalid vertices");
 for(let i=0;i<a.length;i+=3){
  const x=a[i]*.85,y=a[i+1]*.67-.35,z=a[i+2]*.65+9.5;
  if(y<=-3.2||(Math.abs(x)>=15&&z<=6.73))throw Error("room intersection");
  checked++;
 }
}
if(!ribbon.geometry.attributes.position.array.some((v,i)=>v!==before[i]))throw Error("static geometry");
for(const t of [0,2,5,10,20,40])for(let x=-18;x<=18;x+=.4)for(let k=-.98;k<=.98;k+=.035){
 const a=Math.acos(k),p=shellPoint(x,a,t),q=shellPoint(x,2*Math.PI-a,t);
 if(!(Math.hypot(...p.map((v,i)=>v-q[i]))>0))throw Error("collapsed shell");
}
console.log("Checked "+checked+" transformed vertices using Three.js "+T.REVISION);
""", encoding="utf-8")
    subprocess.run([node, str(check)], check=True, timeout=60)


def test_ribbon_end_rings_stay_outside_ultrawide_frustum(tmp_path):
    import shutil
    import subprocess
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("Node unavailable")
    assets = Path(pbr_theme.__file__).parent / "pbr_assets"
    shutil.copyfile(assets / "three.core.min.js", tmp_path / "core.mjs")
    shutil.copyfile(assets / "scene.js", tmp_path / "scene.mjs")
    check = tmp_path / "edge.mjs"
    check.write_text("""
import * as T from "./core.mjs";
import {makeRibbon,shellPoint} from "./scene.mjs";
for(const [rows,sides] of [[144,56],[200,80]]){
 const ribbon=makeRibbon(T,rows,sides),stride=sides+1;
 for(const t of [0,2,5,10,20,40,60]){
  ribbon.update(t);
  const p=ribbon.geometry.attributes.position.array;
  const ringCount=p.length/(3*stride);
  for(const side of [-1,1])for(let j=0;j<=sides;j++){
   const i=((side<0?0:ringCount-1)*stride+j)*3;
   const x=p[i]*.85,z=p[i+2]*.65+9.5;
   const ndc=(side*x-.14)/((20.5-z)*Math.tan(47.55*Math.PI/360)*5);
   if(!(ndc>1.15))throw Error("End ring visible: "+ndc);
  }
  const extra=(ringCount-rows-1)/2;
  for(let i=0;i<=rows;i+=12)for(let j=0;j<=sides;j+=4){
   const v=shellPoint(-18+36*i/rows,(j===sides?0:j)*2*Math.PI/sides,t);
   const n=((extra+i)*stride+j)*3;
   if(Math.abs(p[n]-v[0]*1.55)>1e-5||Math.abs(p[n+1]-(v[1]-.16))>1e-5||Math.abs(p[n+2]-v[2])>1e-5)throw Error("Original loft changed");
  }
 }
}
""", encoding="utf-8")
    subprocess.run([node, str(check)], check=True, timeout=60)


def test_vendored_renderer_accepts_windows_checkout_line_endings(tmp_path, monkeypatch):
    assets = Path(pbr_theme.__file__).parent / "pbr_assets"
    for name in pbr_theme._VENDOR:
        raw = (assets / name).read_bytes()
        (tmp_path / name).write_bytes(raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    monkeypatch.setattr(pbr_theme, "_ASSETS", tmp_path)
    assert pbr_theme.vendor_verified()
    path = tmp_path / "Reflector.js"
    path.write_bytes(path.read_bytes() + b"// unexpected modification")
    assert not pbr_theme.vendor_verified()


def test_weathered_pbr_scene_has_distinct_material_maps_and_local_shadow_lights():
    scene = (Path(pbr_theme.__file__).parent / "pbr_assets" / "scene.js").read_text(encoding="utf-8")
    for token in ("function materialNoise", "chromeMaps=texture(2)", "new T.SpotLight",
                  "spot.castShadow=true", "pbr-hall-v26", "floorWear"):
        assert token in scene
    assert "fetch(" not in scene


def test_missing_bundle_reports_fallback_instead_of_silent_legacy(monkeypatch):
    monkeypatch.setattr(pbr_theme, "scene_bundle", lambda: {})
    assert "asset verification or read failed" in pbr_theme.wrap_scene("<script>void 0;</script>")


def test_production_module_transport_is_same_origin_and_allowlisted():
    page = apply_arctic_theme('<html><head></head><body></body></html>')
    assert "blob:" not in pbr_theme._LOADER
    assert "createObjectURL" not in pbr_theme._LOADER
    assert "/assets/ke-pbr/" in page
    for name in ("three.core.min.js", "three.module.min.js", "Reflector.js", "scene.js"):
        assert pbr_theme.renderer_asset("/assets/ke-pbr/" + name)
    assert b'from "./three.module.min.js"' in pbr_theme.renderer_asset("/assets/ke-pbr/Reflector.js")
    assert pbr_theme.renderer_asset("/assets/ke-pbr/../pbr_theme.py") is None
    assert pbr_theme.renderer_asset("/assets/ke-pbr/LICENSE") is None
    assert "script-src 'self' 'unsafe-inline'" in pbr_theme.DASHBOARD_CSP
    assert "blob:" not in pbr_theme.DASHBOARD_CSP
