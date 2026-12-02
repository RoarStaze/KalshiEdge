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
