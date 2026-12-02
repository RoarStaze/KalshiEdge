"""Self-contained monochrome WebGL snowfield for the local dashboard.

The rendering layer is decorative and has no network, storage, credentials,
trading callbacks, or external assets. All GLSL is original.
"""
from __future__ import annotations

import re
from .site_motion import MOTION_SCRIPT

ARCTIC_STYLE = r"""
html{color-scheme:dark;scrollbar-color:#929399 #45474d}
html body{
 --bg:#777a81;--panel:#484b51;--panel2:#51545a;--line:#a5a6aa;
 --text:#fff;--fg:#fff;--muted:#e1e2e5;--cyan:#e7eff5;
 --accent:#edf2f5;--edge:#a6a8ad;--border:#a6a8ad;
 --mint:#a1f2ce;--pink:#ffb0b7;--amber:#ffe0ab;--radius:2px;
 margin:0;min-height:100vh;position:relative;isolation:isolate;
 background:#74777e!important;color:var(--text);
 font-family:"IBM Plex Mono","Cascadia Mono",Consolas,monospace;
}
html body::before,html body::after{content:none!important;background:none!important;
 animation:none!important;filter:none!important;transform:none!important;will-change:auto!important}
.ke-arctic-world{position:fixed;inset:0;z-index:-1;pointer-events:none;overflow:hidden;
 background:radial-gradient(ellipse at 70% 25%,#c6c7cb,transparent 55%),linear-gradient(160deg,#a4a6ac,#686b72 58%,#43464d)}
#ke-ice-canvas{position:absolute;inset:0;width:100%;height:100%;display:block;opacity:0;transition:opacity .4s}
#ke-ice-canvas.ke-ready{opacity:1}
.ke-arctic-world::after{content:"";position:absolute;inset:0;pointer-events:none;
 background:linear-gradient(180deg,#22242a55,transparent 22%,#292c3240 68%,#14171d75),
 radial-gradient(ellipse at 52% 44%,transparent 30%,#24262b42 100%)}
.ke-ice-frame{position:fixed;inset:14px;pointer-events:none;z-index:0;
 background:linear-gradient(#fff8,#fff8) left top/19px 1px no-repeat,
 linear-gradient(#fff8,#fff8) left top/1px 19px no-repeat,
 linear-gradient(#fff8,#fff8) right top/19px 1px no-repeat,
 linear-gradient(#fff8,#fff8) right top/1px 19px no-repeat,
 linear-gradient(#fff8,#fff8) left bottom/19px 1px no-repeat,
 linear-gradient(#fff8,#fff8) left bottom/1px 19px no-repeat,
 linear-gradient(#fff8,#fff8) right bottom/19px 1px no-repeat,
 linear-gradient(#fff8,#fff8) right bottom/1px 19px no-repeat}
html body :is(.shell,main){position:relative;z-index:1}
html body :is(.site-header,header){border-bottom:1px solid #fff6}
html body :is(.name,.market){font-family:"Segoe UI",system-ui,sans-serif;font-weight:900;letter-spacing:-.055em;font-size:21px}
html body :is(.tag,.eyebrow,.panel-label,.wx-kicker,.gp-kicker,.kpi-label,.datum-label,th,.caption,.site-nav-link){
 font-family:inherit;letter-spacing:.035em;text-transform:uppercase;font-weight:500}
html body :is(h1,h2,h3,.direction,.big,.metric,.kpi-num,.confidence-value){
 font-family:inherit;font-weight:500;letter-spacing:-.05em}
html body :is(.tag,.eyebrow,.panel-label,.wx-kicker,.gp-kicker){color:#f7f8fb!important}
html body :is(.subtitle,.tag,.header-right,.datum-label,.kpi-label,.caption,.sub,small){color:#e8e9ed}
html body :is(.site-header,.wx-heading,.gp-heading,.section-intro){text-shadow:0 1px 5px #24252a}
html body :is(.mark,.market-picker-symbol){background:#eceff3!important;color:#3c3e44!important;
 border:1px solid #fff!important;border-radius:5px!important;
 box-shadow:0 0 18px #fff5,inset 0 1px #fff!important;text-shadow:none}
html body[data-page] :is(.site-nav,.forecast,.context>.manual-trade,.training-card,.history-view .card,.api-card).ke-neon-target,
html body[data-page] :is(.site-nav,.forecast,.context>.manual-trade,.training-card,.history-view .card,.api-card),
html body :is(.card,.wx-panel,.gp-panel,.site-nav,.market-picker summary,.market-picker-menu){
 animation:none!important;
 border:1px solid #e7e8ed66!important;border-radius:2px!important;
 background:linear-gradient(155deg,#34363db5,#25272ec7)!important;
 box-shadow:0 10px 30px #1a1b2140,inset 0 1px #ffffff21!important;
 backdrop-filter:none!important;-webkit-backdrop-filter:none!important
}
html body :is(.site-nav,.market-picker summary){background:#3c3e45d9!important;box-shadow:none!important}
html body :is(.site-nav-link,nav a){border-radius:1px!important;color:#f0f1f4;font-weight:500;font-size:11px;text-transform:uppercase}
html body :is(.site-nav-link.is-active,nav a.active,nav a.current,nav a[aria-current="page"]){
 background:#eef0f3!important;color:#31333a!important;box-shadow:none!important;border-color:#f3f4f6!important}
html body :is(.site-nav-link,nav a):hover{background:#f4f5f628;color:#fff;transform:none}
html body .market-picker-menu a:hover{background:#ffffff20!important;color:#fff!important}
html body :is(.datum,.wx-stat,.gp-stat,.gp-feature,.wx-station,.training-step,.training-count,.rule,.forecast .hero-price-surface,.mt-inputbox,.training-forward){
 background:#f0f1f409!important;border-color:#e1e2e536!important;border-radius:2px!important;box-shadow:none!important}
html body :is(input:not([type="checkbox"]):not([type="radio"]),select,textarea,.filter){
 background:#30323a!important;border:1px solid #bfc1c777!important;color:#fff!important;border-radius:2px!important}
html body :is(button,input,select,textarea){font-family:inherit}
html body button{border-radius:2px!important;box-shadow:none!important}
html body :is(button:not([class]),.train-button,.training-launch .train-button):not(:disabled){
 background:#e9ecf0!important;color:#25272c!important;border:1px solid #fff!important}
html body :is(button.secondary,.train-pause-button){background:#4c4e55!important;color:#fff!important;border-color:#c4c6ca!important}
html body :is(.market-picker summary,.market-picker-menu a,.header-right .chip){color:#f1f2f5!important}
html body button:not(:disabled):hover{filter:brightness(1.12)}
html body button:disabled{cursor:not-allowed}
html body :is(button,a,input,select,textarea,summary):focus-visible{outline:2px solid white!important;outline-offset:3px}
html body :is(.chip,.badge,.wx-badge,.gp-badge,.training-pill,.pill){border-radius:2px!important}
html body th{background:#45474e!important;color:#f0f1f3!important}
html body td{border-color:#e2e3e52b;color:#f4f4f6}
html body tr:hover td{background:#ffffff12}
html body :is(.progress,.training-bar,.wx-bucket-track){background:#65676e;border-radius:1px}
html body :is(.progress>div,.training-bar>div,.wx-bucket-fill){background:linear-gradient(90deg,#a1a4ac,#f4f7fa);border-radius:1px}
html body :is(.wx-panel,.gp-panel,.card) h2{color:#f0f1f3;font-family:inherit;font-weight:500;
 letter-spacing:.035em;font-size:13px;text-transform:uppercase}
html body :is(.status-indicator,.status-indicator.on){box-shadow:none}
html body[data-market="weather"]{--mint:#a1f2ce}
html body[data-market="gold"]{--mint:#a1f2ce}
@media(max-width:700px){.ke-ice-frame{inset:5px}}
@media(prefers-reduced-motion: reduce){
 #ke-ice-canvas{transition:none}
 html body :is(.card,.wx-panel,.gp-panel,.site-nav,.ke-neon-target){animation:none!important}
}
"""

ARCTIC_WORLD = r"""
<div class="ke-arctic-world" aria-hidden="true">
 <canvas id="ke-ice-canvas" aria-hidden="true" tabindex="-1"></canvas>
</div><div class="ke-ice-frame" aria-hidden="true"></div>
"""

# A full-screen original ray-marched ice scene. Heightfield snow, segmented
# dome, tunnel, directional illumination and distance-based atmospheric fog.
ARCTIC_SCRIPT = r"""<script>
(function(){
"use strict";
const canvas=document.getElementById("ke-ice-canvas");
if(!canvas)return;
let gl;
try{gl=canvas.getContext("webgl",{alpha:false,antialias:false,depth:false,stencil:false,powerPreference:"low-power",preserveDrawingBuffer:false});}
catch(_){return;}
if(!gl)return;
const vertex="attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}";
const fragment=`
precision highp float;
uniform vec2 res;
uniform vec2 mouse;
uniform float clock;
float hash(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
float noise(vec2 p){
 vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);
 return mix(mix(hash(i),hash(i+vec2(1,0)),f.x),mix(hash(i+vec2(0,1)),hash(i+vec2(1,1)),f.x),f.y);
}
float fbm(vec2 p){return noise(p)*.57+noise(p*2.07+13.1)*.28+noise(p*4.13-5.7)*.15;}
float terrain(vec2 p){
 float farH=smoothstep(8.,28.,p.y)*7.;
 float side=smoothstep(4.,12.,abs(p.x))*1.7;
 float h=fbm(p*.18)*(1.1+farH+side)+.14*noise(p*1.7);
 float terrainBlend=smoothstep(2.7,6.0,length(p-vec2(0.,5.5)));
 return mix(.22,h,terrainBlend);
}
float arch(vec3 p,float radius){
 return length(vec2(p.x,max(p.y-.66,0.)))-radius;
}
float seams(vec3 p){
 float elev=asin(clamp(p.y/max(length(p),.001),0.,1.));
 float row=elev*3.7;
 float a=atan(p.z,p.x)*2.55+floor(row)*.5;
 float h=min(fract(row),1.-fract(row));
 float v=min(fract(a),1.-fract(a));
 return min(h,v);
}
float dome(vec3 p){
 vec3 q=p-vec3(0.,.22,5.5);
 float r=length(q);
 float seam=1.-smoothstep(.012,.09,seams(q));
 float shell=max(abs(r-2.27)-.20+.13*seam,-q.y);
 float hole=max(arch(q,.66),max(q.z+.65,-q.z-3.5));
 shell=max(shell,-hole);
 float portal=max(abs(arch(q,.85))-.19,abs(q.z+2.18)-.88);
 portal=max(portal,-q.y);
 portal=max(portal,-hole);
 return min(shell,portal);
}
vec2 scene(vec3 p){
 float ground=p.y-terrain(p.xz);
 float ice=dome(p);
 return ground<ice?vec2(ground,0.):vec2(ice,1.);
}
vec3 normalAt(vec3 p){
 vec2 e=vec2(.014,0.);
 return normalize(vec3(scene(p+e.xyy).x-scene(p-e.xyy).x,
 scene(p+e.yxy).x-scene(p-e.yxy).x,scene(p+e.yyx).x-scene(p-e.yyx).x));
}
void main(){
 vec2 uv=(gl_FragCoord.xy-.5*res)/res.y;
 vec3 ro=vec3(1.85+mouse.x*.24,2.65+mouse.y*.12,-5.8);
 vec3 fw=normalize(vec3(0.,1.17,5.5)-ro);
 vec3 rt=normalize(cross(vec3(0.,1.,0.),fw));
 vec3 up=cross(fw,rt);
 vec3 rd=normalize(fw*1.62+rt*uv.x+up*uv.y);
 vec3 sky=mix(vec3(.68,.69,.72),vec3(.86,.87,.89),clamp(rd.y*1.3+.42,0.,1.));
 float d=.1;float mat=-1.;vec3 p=ro;
 for(int i=0;i<100;i++){
  p=ro+rd*d;vec2 s=scene(p);
  if(s.x<.023){mat=s.y;break;}
  d+=clamp(s.x*.48,.025,1.5);
  if(d>80.)break;
 }
 vec3 color=sky;
 if(mat>=0.){
  vec3 n=normalAt(p),light=normalize(vec3(-.6,.85,-.25));
  float diff=max(dot(n,light),0.);
  float grain=fbm(p.xz*13.+p.y*5.);
  float rough=noise(p.xz*72.+p.y*19.);
  float snow=clamp(.54+diff*.31+(grain-.5)*.24+(rough-.5)*.12,0.,1.);
  color=vec3(snow*.98,snow,snow*1.04);
  if(mat>.5){
   vec3 q=p-vec3(0.,.22,5.5);
   float seam=1.-smoothstep(.018,.075,seams(q));
   float rim=pow(1.-max(dot(n,-rd),0.),3.);
   float portal=1.-smoothstep(.03,.12,abs(fract((q.z+3.3)*2.5)-.5));
   float glint=max(seam*.95,portal*.16);
   float stone=.29+diff*.33+(grain-.5)*.20+(rough-.5)*.15;
   color=vec3(stone*.96,stone,stone*1.06)+vec3(.28,.32,.38)*rim;
   color=mix(color,vec3(.93,.97,1.),glint*.85);
  }else{
   float shadow=1.-.28*exp(-.22*dot(p.xz-vec2(.45,5.5),p.xz-vec2(.45,5.5)));
   color*=shadow;
  }
  float mist=1.-exp(-d*.022);
  color=mix(color,sky,mist);
 }
 float fogY=(uv.y+.09)*5.;
 float fogBand=exp(-fogY*fogY)*fbm(vec2(uv.x*2.1+clock*.014,uv.y*8.+12.));
 color=mix(color,vec3(.82,.83,.85),fogBand*.19);
 float vignette=clamp(1.-.19*dot(uv,uv),.66,1.);
 color*=vignette;
 color+=(hash(gl_FragCoord.xy)-.5)*.025;
 gl_FragColor=vec4(clamp(color,0.,1.),1.);
}
`;
function shader(kind,source){
 const s=gl.createShader(kind);gl.shaderSource(s,source);gl.compileShader(s);
 if(!gl.getShaderParameter(s,gl.COMPILE_STATUS)){gl.deleteShader(s);return null;}return s;
}
const vs=shader(gl.VERTEX_SHADER,vertex),fs=shader(gl.FRAGMENT_SHADER,fragment);
if(!vs||!fs){if(vs)gl.deleteShader(vs);if(fs)gl.deleteShader(fs);return;}
const program=gl.createProgram();gl.attachShader(program,vs);gl.attachShader(program,fs);gl.linkProgram(program);
gl.deleteShader(vs);gl.deleteShader(fs);
if(!gl.getProgramParameter(program,gl.LINK_STATUS)){gl.deleteProgram(program);return;}
gl.useProgram(program);
const buffer=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,3,-1,-1,3]),gl.STATIC_DRAW);
const a=gl.getAttribLocation(program,"a");gl.enableVertexAttribArray(a);gl.vertexAttribPointer(a,2,gl.FLOAT,false,0,0);
const res=gl.getUniformLocation(program,"res"),mouse=gl.getUniformLocation(program,"mouse"),clock=gl.getUniformLocation(program,"clock");
const reduced=window.matchMedia("(prefers-reduced-motion: reduce)");
let frame=0,last=-1e9,lost=false,px=0,py=0;
function resize(){
 const scale=Math.min(1,800/Math.max(1,window.innerWidth),450/Math.max(1,window.innerHeight));
 canvas.width=Math.max(1,Math.round(window.innerWidth*scale));
 canvas.height=Math.max(1,Math.round(window.innerHeight*scale));
 gl.viewport(0,0,canvas.width,canvas.height);
}
function draw(now){
 frame=0;
 if(lost||document.hidden)return;
 if(now-last>=150||reduced.matches){
  last=now;
  gl.uniform2f(res,canvas.width,canvas.height);
  gl.uniform2f(mouse,reduced.matches?0:px,reduced.matches?0:py);
  gl.uniform1f(clock,reduced.matches?0:now/1000);
  gl.drawArrays(gl.TRIANGLES,0,3);
  canvas.classList.add("ke-ready");
 }
 if(!reduced.matches)frame=requestAnimationFrame(draw);
}
function start(){
 if(lost||document.hidden)return;
 if(!frame){last=-1e9;frame=requestAnimationFrame(draw);}
}
function stop(){if(frame)cancelAnimationFrame(frame);frame=0;}
window.addEventListener("resize",()=>{if(!lost){resize();start();}},{passive:true});
window.addEventListener("pointermove",e=>{px=e.clientX/Math.max(1,innerWidth)*2-1;py=1-e.clientY/Math.max(1,innerHeight)*2;},{passive:true});
document.addEventListener("visibilitychange",()=>{if(document.hidden)stop();else start();});
if(reduced.addEventListener)reduced.addEventListener("change",()=>{stop();start();});
canvas.addEventListener("webglcontextlost",e=>{e.preventDefault();lost=true;stop();canvas.classList.remove("ke-ready");});
window.addEventListener("pagehide",stop);
window.addEventListener("pageshow",start);
resize();start();
})();
</script>"""


def apply_arctic_theme(page: str) -> str:
    """Apply the scene to an entire document while retaining all controls."""
    if 'id="ke-arctic-theme"' in page:
        return page
    if re.search(r"<body\b[^>]*>", page, flags=re.IGNORECASE) is None or "</head>" not in page:
        raise ValueError("Arctic theme requires a complete HTML document")
    if "</body>" not in page:
        raise ValueError("Arctic theme requires a closing body tag")
    page = page.replace(MOTION_SCRIPT, "")
    page = page.replace("</head>", '<style id="ke-arctic-theme">' + ARCTIC_STYLE + "</style></head>", 1)
    page = re.sub(r"<body\b[^>]*>", lambda match: match.group(0) + ARCTIC_WORLD, page, count=1, flags=re.IGNORECASE)
    return page.replace("</body>", ARCTIC_SCRIPT + "</body>", 1)
