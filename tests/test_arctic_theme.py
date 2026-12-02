from html.parser import HTMLParser

from kalshi_edge.bootstrap.arctic_theme import apply_arctic_theme
from kalshi_edge.bootstrap.site_motion import MOTION_SCRIPT


class Controls(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.ids = []
        self.scripts = 0
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.scripts += 1
        if "id" in dict(attrs) and tag != "style" and not dict(attrs)["id"].startswith("ke-ice-"):
            self.ids.append(dict(attrs)["id"])


def test_theme_preserves_controls_and_script():
    page = '<html><head><style>body{color:white}</style></head><body data-page="trade"><main><button id="buy">Buy</button><input id="amount"><script>fetch("/api/live")</script></main></body></html>'
    themed = apply_arctic_theme(page)
    assert Controls(themed).ids == Controls(page).ids
    assert Controls(themed).scripts == Controls(page).scripts + 1
    assert '<script>fetch("/api/live")</script>' in themed
    assert 'data-page="trade"' in themed
    assert 'pointer-events:none' in themed
    assert 'prefers-reduced-motion: reduce' in themed


def test_theme_removes_legacy_animation_and_is_idempotent():
    page = '<html><head></head><body><main></main>' + MOTION_SCRIPT + '</body></html>'
    themed = apply_arctic_theme(page)
    assert MOTION_SCRIPT not in themed
    assert themed.count('id="ke-arctic-theme"') == 1
    assert themed.count('class="ke-arctic-world"') == 1
    assert apply_arctic_theme(themed) == themed
    assert 'aria-hidden="true"' in themed


def test_theme_applies_to_all_page_layouts():
    for attrs in ('', ' data-page="trade"', ' data-page="weather" data-market="weather"', ' data-page="gold" data-market="gold"'):
        page = '<html><head></head><body' + attrs + '><main class="shell"></main></body></html>'
        themed = apply_arctic_theme(page)
        assert 'class="ke-arctic-world"' in themed
        assert '<body' + attrs + '>' in themed
        assert '<main class="shell"></main>' in themed


def test_real_time_scene_is_decorative_and_local():
    page = '<html><head></head><body><button id="buy">Buy</button></body></html>'
    themed = apply_arctic_theme(page)
    assert '<canvas id="ke-ice-canvas"' in themed
    assert 'getContext("webgl"' in themed
    assert 'gl.drawElements' in themed
    assert 'webglcontextlost' in themed
    assert 'document.hidden' in themed
    assert 'prefers-reduced-motion: reduce' in themed
    assert '<button id="buy">Buy</button>' in themed
    assert 'fetch(' not in themed
    assert '<svg' not in themed


def test_obsidian_flow_preserves_layout_and_uses_passive_mouse():
    page = '<html><head></head><body data-page="trade"><div class="layout"><button id="buy">Buy</button></div></body></html>'
    themed = apply_arctic_theme(page)
    assert 'function ribbonMesh' in themed
    assert 'pointermove' in themed
    assert 'pointer-events:none' in themed
    for forbidden in ('pointerdown', 'pointerup', 'dblclick', 'grid-column:3', 'grid-template-columns:', 'DRAG EMPTY SPACE', 'function terrainMesh', 'function sculptureMesh'):
        assert forbidden not in themed
    assert '<div class="layout"><button id="buy">Buy</button></div>' in themed
    assert 'gl.drawElements' in themed
    assert 'document.hidden' in themed
    assert 'fetch(' not in themed


def test_background_has_live_3d_fallback_and_renderer_diagnostics():
    page = '<html><head></head><body><button id="buy">Buy</button></body></html>'
    themed = apply_arctic_theme(page)
    assert 'function startSoftware3D' in themed
    assert 'function project3D' in themed
    assert 'data-ke-renderer' in themed
    assert 'software-3d' in themed
    assert 'webgl-3d' in themed
    assert 'data-ke-frame' in themed
    assert 'requestAnimationFrame' in themed
    assert 'pointermove' in themed
    assert 'webglcontextlost' in themed
    assert 'pointerdown' not in themed
    assert '<button id="buy">Buy</button>' in themed


def test_liquid_chrome_has_dynamic_geometry_and_energy():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    assert 'vec3 liquidDeform' in themed
    assert 'uniform samplerCube studioMap' in themed
    assert 'vec3 energyEmission' not in themed
    assert 'uniform float time' in themed
    assert 'uniform vec2 pointer' in themed
    assert 'data-ke-renderer' in themed
    assert 'grid-template-columns:' not in themed
    assert 'pointerdown' not in themed


def test_single_liquid_hero_and_motion_clock():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    assert 'const hero=ribbonMesh()' in themed
    assert 'mesh(hero,0,0,0)' in themed
    assert 'const ribbons=' not in themed
    assert 'data-ke-time' in themed
    assert 'data-ke-motion' in themed
    assert 'vec3 liquidDeform' in themed
    assert 'uniform samplerCube studioMap' in themed
    assert 'vec3 energyEmission' not in themed
    assert 'pointerdown' not in themed
    assert 'grid-template-columns:' not in themed


def test_liquid_motion_defaults_to_live_and_has_heartbeat():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    assert 'override==="off"||(override==="auto"&&systemReduced.matches)' in themed
    assert 'function scheduleFrame' in themed
    assert 'data-ke-heartbeat' in themed
    assert 'data-ke-motion' in themed
    assert 'debug3d' in themed
    assert 'pointerdown' not in themed
    assert 'grid-template-columns:' not in themed


def test_liquid_chrome_hd_ripples_preserve_layout():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    assert 'uniform vec4 wake' in themed
    assert 'gl.uniform4f(uni.wake' in themed
    assert 'studio(world,r,roughness)' in themed
    assert '3840/w,2160/h' in themed
    assert 'data-ke-resolution' in themed
    assert 'quality")==="ultra"' in themed
    assert 'const hero=ribbonMesh()' in themed
    assert 'grid-template-columns:' not in themed
    assert 'pointerdown' not in themed


def test_viscous_chrome_uses_bounded_fixed_step_motion():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    assert 'uniform float fluid[32]' in themed
    assert 'function stepFluid(dt,driveX,driveY)' in themed
    assert 'stepFluid(1/120,smX,drive)' in themed
    assert 'gl.uniform1fv(uni["fluid[0]"],fluid)' in themed
    assert 'data-ke-fluid' in themed
    assert 'wakeStart' not in themed
    assert 'pointerdown' not in themed
    assert 'grid-template-columns:' not in themed


def test_optical_chrome_refined_edges_and_supersampling():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    assert 'rows=464,sides=136' in themed
    assert (464 + 1) * (136 + 1) <= 65536
    assert 'float channelPhase(vec2 st)' not in themed
    assert 'pixelRatio=(devicePixelRatio||1)*(ultra?1.5:1)' in themed
    assert 'quality>.80' in themed
    assert 'stepFluid(1/120,smX,drive)' in themed
    assert 'grid-template-columns:' not in themed
    assert 'pointerdown' not in themed


def test_studio_chrome_uses_spatial_lights_not_material_stripes():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    assert 'uniform samplerCube studioMap' in themed
    assert 'textureCube(studioMap' in themed
    assert 'gl.generateMipmap(gl.TEXTURE_CUBE_MAP)' in themed
    assert 'pointer.x*.055' in themed and 'pointer.y*.038' in themed
    assert 'p.y+=h*.10' in themed
    assert 'p.z+=h*.05' in themed
    assert 'energyEmission' not in themed
    assert 'channelPhase' not in themed
    assert 'grid-template-columns:' not in themed
    assert 'pointerdown' not in themed


def test_environment_reflections_cover_the_full_ribbon():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    assert 'uniform samplerCube studioMap' in themed
    assert 'vec3 reflectedPanel' not in themed
    assert 'vec3 sculptedLoft(float x,float k,float phaseTime)' in themed
    assert 'p.z+=sin(a)*(.20+.045*(1.-k*k))' in themed
    assert 'p.y+=h*.10' in themed
    assert 'energyEmission' not in themed
    assert 'channelPhase' not in themed
    assert 'function scheduleFrame' in themed


def test_chrome_uses_asymmetric_curled_sheet_geometry():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    assert 'vec3 sculptedLoft' in themed
    assert 'vec3 p=sculptedLoft(x,k,time)' in themed
    assert 'x+.75*k*sin(x*.31+.7)+.26*k*k*sin(x*.5)' in themed
    assert 'energyEmission' not in themed
    assert 'channelPhase' not in themed
    assert 'grid-template-columns:' not in themed
    assert 'pointerdown' not in themed


def test_chrome_uses_mipmapped_studio_environment():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    assert 'function createStudioMap()' in themed
    assert 'gl.TEXTURE_CUBE_MAP_POSITIVE_X+face' in themed
    assert 'gl.LINEAR_MIPMAP_LINEAR' in themed
    assert 'gl.generateMipmap(gl.TEXTURE_CUBE_MAP)' in themed
    assert 'textureCube(studioMap' in themed
    assert 'vec3 sculptedLoft' in themed
    assert 'function scheduleFrame' in themed
    assert 'pointerdown' not in themed


def test_chrome_atmosphere_has_depth_and_safe_postprocessing():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    assert 'function createAtmospherePass()' in themed
    assert 'gl.FRAMEBUFFER_COMPLETE' in themed
    assert 'vec3 roomRadiance' in themed
    assert 'float transmittance' in themed
    assert 'data-ke-atmosphere' in themed
    assert 'Contrast-adaptive subpixel smoothing' in themed
    assert 'function scheduleFrame' in themed
    assert 'pointerdown' not in themed
    assert 'grid-template-columns:' not in themed


def test_liquid_chrome_reflects_visible_folds_with_depth():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    assert 'uniform float geometryPass' in themed
    assert 'vec3 traceFoldReflection' in themed
    assert 'geometry=target(' in themed
    assert 'data-ke-reflections' in themed
    assert 'float occlusionFromDepth' in themed
    assert 'gl.disable(gl.DITHER)' in themed
    assert 'function scheduleFrame' in themed
    assert 'pointerdown' not in themed
    assert 'grid-template-columns:' not in themed


def test_brutalist_room_and_forecast_palette_are_live_and_decorative():
    themed = apply_arctic_theme('<html><head></head><body data-page="trade"><div id="direction">UP</div></body></html>')
    for expected in ('function forecastTone()', 'function advancePalette(now)', 'function buildBrutalistRoom()', 'uniform vec3 accentLight', 'uniform float mirrorPass', 'mesh(room.floor,2,0,1)', 'data-ke-forecast-tone', 'function scheduleFrame', 'vec3 traceFoldReflection', 'new MutationObserver', 'NEUTRAL:[1.,1.,1.]', '--ke-rgb'):
        assert expected in themed
    assert '<div id="direction">UP</div>' in themed
    assert 'pointerdown' not in themed
    assert 'grid-template-columns:' not in themed
    assert 'fetch(' not in themed


def test_architectural_hall_has_textured_concrete_and_polished_floor():
    themed = apply_arctic_theme('<html><head></head><body data-page="trade"><div id="direction">DOWN</div></body></html>')
    for token in ('float concreteNoise', 'float formTie', 'float floorFresnel', 'const hallFloor=-3.2', 'function buildBrutalistRoom', 'vec3 sculptedLoft', 'uniform vec3 accentLight', 'function advancePalette', 'function scheduleFrame'):
        assert token in themed
    assert 'pointerdown' not in themed
    assert 'grid-template-columns:' not in themed
    assert 'fetch(' not in themed


def test_brutalist_gallery_reference_background():
    themed = apply_arctic_theme('<html><head></head><body data-page="trade"><div id="direction">DOWN</div></body></html>')
    for token in ('vec3 fixtureRadiance', 'float reflectedFixture', 'const pierDepths=[4.2,2,-.5,-14,-32,-56]', 'wing(15.0,5.3,-79.5,21.8,hallCeiling,22)', 'data-ke-architecture","gallery-v25"', 'float floorFresnel', 'function advancePalette'):
        assert token in themed
    assert 'pointerdown' not in themed
    assert 'grid-template-columns:' not in themed
    assert 'fetch(' not in themed


def test_open_gallery_has_separate_floor_slabs_and_emissive_joints():
    themed = apply_arctic_theme('<html><head></head><body data-page="trade"><div id="direction">DOWN</div></body></html>')
    for token in ('function buildTiledFloor()', 'floor.quad(top,[0,1,0])', 'floor.quad([rim[i],rim[j],top[j],top[i]],ns[i])', 'mesh(room.joints,2,0,4)', 'mesh(room.floorLightPlane,2,0,7)', 'float periodicStripCoverage', 'floorJointRadiance', 'const gap=.075,bevel=.025,drop=.018,step=3'):
        assert token in themed
    assert 'wing(7.65,hallFloor,4.8,15.5,3.55,5.78)' not in themed
    assert 'pointerdown' not in themed
    assert 'grid-template-columns:' not in themed


def test_gallery_camera_is_low_and_restores_hero_projection():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    assert 'function architectureCamera(mx,my,aspect)' in themed
    assert 'const eye=[mx*.12,-1.45+my*.05,20.5]' in themed
    assert 'const target=[eye[0],eye[1],0]' in themed
    room_view = themed.index('gl.uniformMatrix4fv(uni.vp,false,roomCamera.vp)')
    floor = themed.index('mesh(room.floor,2,0,1)', room_view)
    restored = themed.index('gl.uniformMatrix4fv(uni.vp,false,vp)', floor)
    hero = themed.index('gl.clear(gl.DEPTH_BUFFER_BIT);mesh(hero,0,0,0)', restored)
    assert room_view < floor < restored < hero
    assert 'const eye=[.15+smX*.42,1.65+smY*.25,16.8]' in themed


def test_architectural_projection_keeps_verticals_and_floor_framing():
    import shutil
    import subprocess
    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required to exercise the actual WebGL camera matrix")
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    matrices = themed[themed.index('function multiply('):themed.index('gl.enable(gl.DEPTH_TEST)', themed.index('function multiply('))]
    camera = themed[themed.index('function architectureCamera('):themed.index('function draw(now)', themed.index('function architectureCamera('))]
    helpers = """
const dot=(a,b)=>a.reduce((s,x,i)=>s+x*b[i],0),sub=(a,b)=>a.map((x,i)=>x-b[i]),unit=a=>a.map(x=>x/Math.hypot(...a)),cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
"""
    check = """
const {eye,vp}=architectureCamera(0,0,2048/754);
function project(p){let a=[...p,1],q=[0,0,0,0];for(let r=0;r<4;r++)for(let i=0;i<4;i++)q[r]+=vp[i*4+r]*a[i];return [(q[0]/q[3]+1)/2,(1-q[1]/q[3])/2];}
const top=project([-15.65,5.3,1]),bottom=project([-15.65,-3.2,1]);
const horizon=project([eye[0],eye[1],-1000])[1];
if(Math.abs(top[0]-bottom[0])>.005)throw Error('leaning pillar');
if(horizon<.60||horizon>.70||bottom[1]<.73||bottom[1]>.84)throw Error('floor framing');
"""
    subprocess.run([node, "-e", helpers+matrices+camera+check], check=True, timeout=10)


def test_gallery_shadow_map_covers_architecture_and_liquid_chrome():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    for token in (
        'function portalWall', 'function createHallShadowMap()',
        'uniform sampler2D hallShadowMap', 'mesh(room.solid,2,0,0);mesh(hero,0,0,0)',
        'hallShadowVisibility(p,n)', 'hallShadowVisibility(shadowPoint,shadowNormal)',
        'hallShadows.render()', 'data-ke-shadows', 'depth-pcf',
    ):
        assert token in themed
    assert 'fetch(' not in themed


def test_scene_navigation_carries_visual_state_without_intercepting_controls():
    themed = apply_arctic_theme('<html><head></head><body><button id="buy">Buy</button></body></html>')
    for token in (
        '@view-transition{navigation:auto}', 'ke-scene-continuity-v1',
        'sessionStorage.getItem(continuityKey)', 'sessionStorage.removeItem(continuityKey)',
        'window.addEventListener("pagehide",saveSceneContinuity)',
        'sceneTime(now)', 'data-ke-scene-restored', 'data-ke-studio-cache',
        'ke-studio-map-v14-256', 'ke-route-enter',
    ):
        assert token in themed
    assert '<button id="buy">Buy</button>' in themed
    assert 'fetch(' not in themed
    assert 'history.pushState' not in themed
    assert 'preventDefault()' not in themed.replace('e.preventDefault();if(lost)', 'if(lost)')


def test_reflection_stability_and_ribbon_surface():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    for token in ('float filteredHallCompare', 'if(mirrorPass>.5&&world.y>=-3.2)discard;', 'float weatheredConcrete', 'const hallCeiling=8.2', 'const pierDepths=[4.2,2,-.5,-14,-32,-56]'):
        assert token in themed
    assert 'r=normalize(r+vec3((streak-.5)' not in themed


def test_floor_lighting_uses_integrated_coverage_not_thin_rasterized_strips():
    import shutil
    import subprocess
    import pytest
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    assert 'mesh(room.jointLights,2,0,5)' not in themed
    assert 'mesh(room.jointWhite,2,0,6)' not in themed
    assert 'gl.depthMask(false);mesh(room.floorLightPlane,2,0,7);gl.depthMask(true)' in themed
    assert 'p.z+=sin(a)*(.20+.045*(1.-k*k))' in themed
    assert 'float A=bell((k-r1)/(.25+.06*bell(x*.17)))' in themed
    assert 'float B=bell((k-r2)/(.29+.06*sin(x*.23+1.)))' in themed
    assert 'float C=bell((k-r3)/(.22+.07*bell((x-5.)*.20)))' in themed
    assert 'if(mirrorPass>.5&&world.y>=-3.2)discard;' in themed
    node = shutil.which("node")
    if not node:
        pytest.skip("Node needed for numerical shader coverage regression")
    # These two scalar GLSL functions are valid JS after type translation.
    source = themed[themed.index('float stripIntegral('):themed.index('vec4 filteredFloorLights')]
    source = source.replace('float stripIntegral', 'function stripIntegral').replace('float periodicStripCoverage', 'function periodicStripCoverage').replace('float q=', 'let q=').replace('float h=', 'let h=').replace('float ', '')
    check = """
const floor=Math.floor,fract=x=>x-Math.floor(x),max=Math.max,clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
for(const period of [3,6,9])for(const footprint of [.005,.044,.08,.5,3,12,100]){
 let sum=0,N=30000;
 for(let i=0;i<N;i++){const v=periodicStripCoverage((i+.5)*period/N,period,.044,footprint);if(v<0||v>1||!Number.isFinite(v))throw Error('coverage bounds');sum+=v;}
 if(Math.abs(sum/N-.044/period)>.0001)throw Error('energy drift');
}
for(let x=-3;x<=3;x+=.001){let a=periodicStripCoverage(x,3,.044,.2),b=periodicStripCoverage(x+.0001,3,.044,.2);if(Math.abs(a-b)>.00051)throw Error('discontinuity');}
"""
    subprocess.run([node, "-e", source+check], check=True, timeout=10)


def test_reference_gallery_places_three_foreground_fixtures_in_view():
    import math
    import re
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    depths = [float(v) for v in re.search(r'const pierDepths=\[([^]]+)\]', themed)[1].split(',')]
    for z, lo, hi in zip(depths[:3], [.065,.125,.17], [.10,.16,.22]):
        x = .5 - 15.65 / (2 * (20.5-z-.72) * math.tan(.83/2) * (2048/754))
        assert lo < x < hi
    assert 'vec3 grazingGalleryLight' in themed
    assert 'vec3 floorFixtureReflection' in themed
    assert 'p.z+=sin(a)*(.20+.045*(1.-k*k))' in themed
    assert 'float periodicStripCoverage' in themed


def test_legacy_ribbon_preserves_inner_rings_and_has_hidden_extensions():
    import shutil
    import subprocess
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("Node unavailable")
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    start = themed.index('function ribbonMesh(){')
    end = themed.index('const bg=upload', start)
    check = """
const upload=(v,i)=>({v,i});
const m=ribbonMesh(),stride=137;
const rings=m.v.length/(11*stride);
const pad=(rings-465)/2;
if(pad<1||m.v.length/11>65536||!m.i.every(i=>i>=0&&i<m.v.length/11))throw Error("invalid extension");
for(let i=0;i<=464;i++)if(Math.abs(m.v[((pad+i)*stride)*11+9]-(-.52+i/464*2.04))>1e-9)throw Error("original mesh changed");
if(m.v[9]>-1.3||m.v[m.v.length-2]<2.3)throw Error("insufficient overhang");
"""
    subprocess.run([node, "-e", themed[start:end]+check], check=True, timeout=10)


def test_right_edge_continuation_and_weathered_fallback():
    themed = apply_arctic_theme('<html><head></head><body></body></html>')
    assert 'vec3 stabilizeRightContour' in themed
    assert 'p=stabilizeRightContour(p,x,k,a);' in themed
    assert 'float metalPatina' in themed
    assert 'float stoneWear' in themed
    assert 'data-ke-pbr-fallback' in themed
    assert 'ke-renderer-status' in themed


def test_right_contour_does_not_fold_back_in_camera_projection(tmp_path):
    import shutil
    import subprocess
    from pathlib import Path
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("Node unavailable")
    from kalshi_edge.bootstrap import pbr_theme
    source = (Path(pbr_theme.__file__).parent / "pbr_assets" / "scene.js").read_text(encoding="utf-8")
    (tmp_path / "scene.mjs").write_text(source, encoding="utf-8")
    script = tmp_path / "projection.mjs"
    script.write_text("""
import {loft} from "./scene.mjs";
const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0);
function project(v,mx,my){
 const eye=[.15+mx*.42,1.65+my*.25,16.8],f=[-eye[0],-.65-eye[1],-16.8],d=Math.hypot(...f),z=f.map(x=>-x/d),u=[z[2],0,-z[0]],a=Math.hypot(...u),x=u.map(v=>v/a),q=v.map((v,i)=>v-eye[i]);
 return dot(q,x)/(-dot(q,z))/Math.tan(.83/2)/(2048/755);
}
let checked=0,oldFolds=0,newFolds=0;
for(const mx of [-1,0,1])for(const my of [-1,1])for(let t=0;t<=60;t+=3)for(let j=0;j<48;j++){
 const a=j*Math.PI*2/48,k=Math.cos(a);let prev=null,oldPrev=null;
 for(let x=4;x<27;x+=.20){
  const p=loft(x,k,t);p[2]+=Math.sin(a)*(.20+.045*(1-k*k));
  const old=project(p,mx,my);if(oldPrev!==null&&old>.58&&old<1.1&&old<oldPrev)oldFolds++;oldPrev=old;
  const u=Math.min(1,Math.max(0,(x-8)/10)),w=u*u*(3-2*u);
  p[0]+=(x-p[0])*w;p[2]+=((-1.8+.03*(x-18)+.32*k+.10*Math.sin(a))-p[2])*w;p[1]-=.22;
  const q=project(p,mx,my);
  if(prev!==null&&q>.58&&q<1.1){checked++;if(q<prev)newFolds++;}prev=q;
 }
}
if(!oldFolds||newFolds||checked<100000)throw Error(JSON.stringify({oldFolds,newFolds,checked}));
console.log(JSON.stringify({oldFolds,newFolds,checked}));
""", encoding="utf-8")
    subprocess.run([node, str(script)], check=True, timeout=60)
