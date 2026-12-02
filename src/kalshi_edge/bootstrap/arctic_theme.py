"""Liquid Chrome: self-contained passive WebGL backdrop for the local dashboard.

The rendering layer is decorative and has no network, credentials,
trading callbacks, or external assets. Same-tab session storage caches only
visual continuity state and generated lighting textures. The legacy scene uses original geometry and GLSL; the default PBR scene uses
locally bundled Three.js under the MIT license.
"""
from __future__ import annotations

import re
from .site_motion import MOTION_SCRIPT
from .pbr_theme import wrap_scene

ARCTIC_STYLE = r"""
/* Keep route changes decorative and preserve normal document/trading lifecycle. */
@view-transition{navigation:auto}
::view-transition-group(root){animation-duration:240ms;animation-timing-function:ease-in-out}
html[data-ke-scene-restored] #ke-ice-canvas{transition:none}
html[data-ke-nav-fallback] .shell{animation:ke-route-enter 180ms ease-out both}
@keyframes ke-route-enter{from{opacity:.75}to{opacity:1}}
@media(prefers-reduced-motion:reduce){::view-transition-group(root){animation-duration:0s}html[data-ke-nav-fallback] .shell{animation:none}}

/* LIQUID CHROME — background only; site_pages owns the layout. */
html{color-scheme:dark;scrollbar-color:#a3a8b0 #353b44}
html body{
 --bg:#0b101a;--panel:#222830;--panel2:#303741;--line:#ffffff40;
 --text:#fafbfe;--fg:#fafbfe;--muted:#d5d9df;--cyan:#dfeaff;
 --accent:#edf3ff;--edge:#ffffff55;--border:#ffffff55;
 --mint:#76efc5;--pink:#ff8d9e;--amber:#f8cf91;--radius:6px;
 margin:0;min-height:100vh;position:relative;isolation:isolate;
 background:#0b101a!important;color:var(--text);
 font-family:"Segoe UI",system-ui,sans-serif;
}
html body::before,html body::after{content:none!important;background:none!important;animation:none!important;filter:none!important;transform:none!important}
.ke-arctic-world{position:fixed;inset:0;z-index:-1;pointer-events:none;overflow:hidden;
 background:#05080d}
#ke-ice-canvas{position:absolute;inset:0;width:100%;height:100%;display:block;opacity:0;transition:opacity .4s}
#ke-ice-canvas.ke-ready{opacity:1}
#ke-renderer-status{position:fixed;bottom:8px;left:10px;z-index:10000;pointer-events:none;color:#e0e5ed;background:#080b11d9;padding:5px 8px;border:1px solid #ffffff30;border-radius:3px;font:10px/1.4 monospace;max-width:85vw;overflow-wrap:anywhere}
#ke-renderer-status[hidden]{display:none}
.ke-arctic-world::after{content:"";position:absolute;inset:0;pointer-events:none;
 background:radial-gradient(ellipse at center,transparent 40%,#070a111a 100%)}
html body :is(.shell,main){position:relative;z-index:1}
html body :is(.site-header,header){border-bottom:1px solid #ffffff35}
html body :is(.name,.market){font-family:"Segoe UI",system-ui,sans-serif;font-weight:850;letter-spacing:-.04em;font-size:21px}
html body :is(.tag,.eyebrow,.panel-label,.wx-kicker,.gp-kicker,.kpi-label,.datum-label,th,.caption,.site-nav-link){
 font-family:"Cascadia Mono",Consolas,monospace;letter-spacing:.06em;text-transform:uppercase;font-weight:500}
html body :is(h1,h2,h3,.direction,.big,.metric,.kpi-num,.confidence-value){font-weight:600;letter-spacing:-.04em}
html body :is(.tag,.eyebrow,.panel-label,.wx-kicker,.gp-kicker){color:#f7f8fb!important}
html body :is(.subtitle,.tag,.header-right,.datum-label,.kpi-label,.caption,.sub,small){color:#dbe0e7}
html body :is(.site-header,.wx-heading,.gp-heading,.section-intro){text-shadow:0 1px 7px #202733}
html body :is(.mark,.market-picker-symbol){background:#eef2f7!important;color:#292f38!important;
 border:1px solid #fff!important;border-radius:4px!important;box-shadow:0 0 16px #ffffff38!important;text-shadow:none}
html body[data-page] :is(.site-nav,.forecast,.context>.manual-trade,.training-card,.history-view .card,.api-card).ke-neon-target,
html body[data-page] :is(.site-nav,.forecast,.context>.manual-trade,.training-card,.history-view .card,.api-card),
html body :is(.card,.wx-panel,.gp-panel,.site-nav,.market-picker summary,.market-picker-menu){
 animation:none!important;border:1px solid #b1c7e341!important;border-radius:6px!important;
 background:linear-gradient(145deg,#111923c7,#0b121dd9)!important;
 box-shadow:0 10px 38px #161c2930,inset 0 1px #ffffff17!important;
 backdrop-filter:none!important;-webkit-backdrop-filter:none!important
}
html body :is(.site-nav,.market-picker summary){background:#111a27e8!important;box-shadow:none!important;border-radius:3px!important}
html body :is(.site-nav-link,nav a){border-radius:2px!important;color:#eff2f7;font-weight:600;font-size:12px;text-transform:uppercase}
html body :is(.site-nav-link.is-active,nav a.active,nav a.current,nav a[aria-current="page"]){
 background:#f1f4f9!important;color:#252b35!important;box-shadow:none!important;border-color:#fff!important;text-shadow:none}
html body :is(.site-nav-link,nav a):hover{background:#ffffff23;color:#fff;transform:none}
html body .market-picker-menu a:hover{background:#ffffff20!important;color:#fff!important}
html body :is(.datum,.wx-stat,.gp-stat,.gp-feature,.wx-station,.training-step,.training-count,.rule,.forecast .hero-price-surface,.mt-inputbox,.training-forward){
 background:#f1f4fa0b!important;border-color:#e1e7ef32!important;border-radius:4px!important;box-shadow:none!important}
html body :is(input:not([type="checkbox"]):not([type="radio"]),select,textarea,.filter){
 background:#252b35!important;border:1px solid #bfc9d655!important;color:#fff!important;border-radius:3px!important}
html body .manual-trade .mt-inputbox input{background:transparent!important;border:0!important}
html body :is(button,input,select,textarea){font-family:inherit}
html body button{border-radius:4px!important;box-shadow:none!important}
html body :is(button:not([class]),.train-button,.training-launch .train-button):not(:disabled){
 background:#e9edf3!important;color:#252b35!important;border:1px solid #fff!important}
html body :is(button.secondary,.train-pause-button){background:#343c49!important;color:#fff!important;border-color:#bfc9d6!important}
html body :is(.market-picker summary,.market-picker-menu a,.header-right .chip){color:#f1f2f5!important}
html body button:not(:disabled):hover{filter:brightness(1.12)}
html body button:disabled{cursor:not-allowed}
html body :is(button,a,input,select,textarea,summary):focus-visible{outline:2px solid #fff!important;outline-offset:3px}
html body :is(.chip,.badge,.wx-badge,.gp-badge,.training-pill,.pill){border-radius:3px!important}
html body th{background:#363f4c!important;color:#f0f3f8!important}
html body td{border-color:#e2e7ef2b;color:#f4f6f9}
html body tr:hover td{background:#ffffff12}
html body :is(.progress,.training-bar,.wx-bucket-track){background:#656e7c;border-radius:2px}
html body :is(.progress>div,.training-bar>div,.wx-bucket-fill){background:linear-gradient(90deg,#aeb8c8,#f6f8ff);border-radius:2px}
html body .forecast .progress>div{background:var(--mint)}
html body :is(.wx-panel,.gp-panel,.card) h2{color:#f0f3f8;font-family:"Cascadia Mono",Consolas,monospace;font-weight:500;letter-spacing:.035em;font-size:13px;text-transform:uppercase}
html body :is(.status-indicator,.status-indicator.on){box-shadow:none}
html body[data-market="weather"]{--mint:#76efc5}
html body[data-market="gold"]{--mint:#76efc5}
/* Forecast-driven accents are decorative; order buttons retain their semantic colors. */
html body[data-page="trade"] :is(.forecast,.context>.manual-trade),
html body[data-page="trade"] :is(.forecast,.context>.manual-trade).ke-neon-target{
 border-color:rgb(var(--ke-rgb,255 255 255) / .36)!important;
 box-shadow:0 10px 38px #0006,inset 0 1px rgb(var(--ke-rgb,255 255 255) / .14),0 0 16px rgb(var(--ke-rgb,255 255 255) / .07)!important;
}
html body[data-page="trade"] #direction{color:rgb(var(--ke-rgb,255 255 255))!important}
@media(prefers-reduced-motion: reduce){
 #ke-ice-canvas{transition:none}
 html body :is(.card,.wx-panel,.gp-panel,.site-nav,.ke-neon-target){animation:none!important}
}
"""

ARCTIC_WORLD = r"""
<div class="ke-arctic-world" aria-hidden="true">
 <canvas id="ke-ice-canvas" aria-hidden="true" tabindex="-1"></canvas>
</div>
<div id="ke-renderer-status" role="status" hidden></div>
"""

ARCTIC_SCRIPT = r"""<script>
(function(){
"use strict";
const canvas=document.getElementById("ke-ice-canvas");
if(!canvas)return;
const status=document.documentElement;
status.setAttribute("data-ke-renderer","initializing");
const systemReduced=window.matchMedia("(prefers-reduced-motion: reduce)");
const override=new URLSearchParams(window.location.search).get("motion");
const reduced={get matches(){return override==="off"||(override==="auto"&&systemReduced.matches);},addEventListener:(event,fn)=>systemReduced.addEventListener?.(event,fn)};
const debug=new URLSearchParams(window.location.search).get("debug3d")==="1";
let debugPanel=null;
if(debug){debugPanel=document.createElement("div");debugPanel.id="ke-ice-debug";debugPanel.style.cssText="position:fixed;bottom:12px;left:12px;z-index:9999;pointer-events:none;padding:8px 12px;background:#060a12e8;border:1px solid #647a98;color:#e1efff;font:12px monospace;white-space:pre";document.body.appendChild(debugPanel);}
function recordMotion(time,frames){
 status.setAttribute("data-ke-frame",String(frames));status.setAttribute("data-ke-time",time.toFixed(3));status.setAttribute("data-ke-motion",reduced.matches?"reduced":"live");status.setAttribute("data-ke-heartbeat",String(Math.round(performance.now())));
 if(debugPanel)debugPanel.textContent=[status.getAttribute("data-ke-renderer"),status.getAttribute("data-ke-motion"),"frame "+frames,"time "+time.toFixed(2)+"s","OS reduced motion: "+systemReduced.matches,status.getAttribute("data-ke-resolution")||""].join(" | ");
}
// RAF is preferred, but a visible tab with a stalled RAF callback can still draw.
function scheduleFrame(callback){
 let active=true,rafId=0,timerId=0;
 function cancel(){active=false;cancelAnimationFrame(rafId);clearTimeout(timerId);}
 function fire(now){if(!active)return;cancel();callback(now);}
 rafId=requestAnimationFrame(fire);timerId=setTimeout(()=>fire(performance.now()),200);
 return {cancel};
}
function cancelScheduledFrame(ticket){if(ticket)ticket.cancel();}
// Read only the existing displayed forecast, never the order side or price.
const tones={UP:[.028,.94,.25],DOWN:[1.,.018,.065],NEUTRAL:[1.,1.,1.]};
// Keep cosmetic state only across same-tab document navigation. No trading state or credentials.
const continuityKey="ke-scene-continuity-v1";
let previousScene=null;
try{
 const raw=JSON.parse(sessionStorage.getItem(continuityKey)||"null");
 if(raw&&Number.isFinite(raw.savedAt)&&Date.now()-raw.savedAt>=0&&Date.now()-raw.savedAt<15000&&
    Array.isArray(raw.rgb)&&raw.rgb.length===3&&raw.rgb.every(v=>Number.isFinite(v)&&v>=0&&v<=1)&&
    Number.isFinite(raw.phase)&&raw.phase>=0&&raw.phase<86400&&Object.hasOwn(tones,raw.tone))previousScene=raw;
 sessionStorage.removeItem(continuityKey);
}catch(_){}
const phaseOffset=previousScene?previousScene.phase+(Date.now()-previousScene.savedAt)*.001-performance.now()*.001:0;
function sceneTime(now){return reduced.matches?0:Math.max(0,phaseOffset+now*.001);}
let palette=previousScene?previousScene.rgb.slice():tones.NEUTRAL.slice(),paletteFrom=palette.slice(),paletteTarget=previousScene?previousScene.tone:"NEUTRAL",paletteStart=performance.now(),paletteDuration=1100,viaWhite=false;
if(previousScene){
 status.setAttribute("data-ke-scene-restored", "true");
 status.style.setProperty("--ke-rgb",palette.map(v=>Math.round(255*Math.pow(v,.4545))).join(" "));
 if(!("onpagereveal" in window))status.setAttribute("data-ke-nav-fallback","true");
}
function saveSceneContinuity(){
 try{sessionStorage.setItem(continuityKey,JSON.stringify({rgb:palette,tone:paletteTarget,phase:sceneTime(performance.now()),savedAt:Date.now()}));}catch(_){}
}
window.addEventListener("pagehide",saveSceneContinuity);
window.addEventListener("pageswap",saveSceneContinuity);
function forecastTone(){
 const node=document.body.dataset.page==="trade"?document.getElementById("direction"):null;
 const value=node?.textContent.trim().toUpperCase();
 return value==="UP"||value==="DOWN"?value:"NEUTRAL";
}
function advancePalette(now){
 const next=forecastTone();
 if(next!==paletteTarget){
  paletteFrom=palette.slice();viaWhite=paletteTarget!=="NEUTRAL"&&next!=="NEUTRAL";
  paletteTarget=next;paletteStart=now;paletteDuration=viaWhite?1600:1100;
 }
 const t=reduced.matches?1:Math.max(0,Math.min(1,(now-paletteStart)/paletteDuration));
 let a=paletteFrom,b=tones[paletteTarget],u=t;
 if(viaWhite){if(t<.5){b=tones.NEUTRAL;u=t*2;}else{a=tones.NEUTRAL;u=t*2-1;}}
 u=u*u*(3-2*u);palette=a.map((v,i)=>v+(b[i]-v)*u);
 const rgb=palette.map(v=>Math.round(255*Math.pow(v,.4545))).join(" ");
 status.style.setProperty("--ke-rgb",rgb);
 status.setAttribute("data-ke-forecast-tone",paletteTarget);
 status.setAttribute("data-ke-accent",rgb);
 return palette;
}
function watchForecast(redraw){
 const node=document.getElementById("direction");
 if(node&&typeof MutationObserver!=="undefined")new MutationObserver(()=>{if(reduced.matches&&forecastTone()!==paletteTarget)redraw();}).observe(node,{childList:true,characterData:true,subtree:true});
}
function startSoftware3D(reason){
 const surface=document.createElement("canvas");
 surface.id="ke-ice-canvas";surface.setAttribute("aria-hidden","true");surface.tabIndex=-1;
 const ctx=surface.getContext("2d",{alpha:false});
 if(!ctx){document.documentElement.setAttribute("data-ke-renderer","unavailable");console.error("KalshiEdge 3D: no rendering context",reason);return;}
 canvas.replaceWith(surface);
 const status=document.documentElement;
 status.setAttribute("data-ke-renderer","software-3d");status.setAttribute("data-ke-renderer-reason",reason);
 console.warn("KalshiEdge: using live software 3D renderer",reason);
 const clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
 let targetX=0,targetY=0,mx=0,my=0,raf=0,last=-1e9,frames=0;
 function resize(){const w=Math.max(1,innerWidth),h=Math.max(1,innerHeight),s=Math.min(1,1440/w,900/h);surface.width=Math.round(w*s);surface.height=Math.round(h*s);}
 function project3D(p,w,h){const depth=14.5-p[2];const f=h*1.135/depth;return [w*.5+(p[0]-mx*.55)*f,h*.5-(p[1]-my*.35)*f,p[2]];}
 function render(now){
  raf=0;if(document.hidden)return;
  if(now-last>=32||reduced.matches){
   last=now;const t=sceneTime(now);const accent=advancePalette(now);
   mx=reduced.matches?0:mx+(targetX-mx)*.10;my=reduced.matches?0:my+(targetY-my)*.10;
   const w=surface.width,h=surface.height;
   const bg=ctx.createRadialGradient(w*(.18+mx*.08),h*(.30-my*.07),0,w*.5,h*.5,w*.85);
   bg.addColorStop(0,"rgb("+accent.map(v=>Math.round(22+23*v)).join(",")+")");bg.addColorStop(.46,"#111216");bg.addColorStop(1,"#050608");ctx.fillStyle=bg;ctx.fillRect(0,0,w,h);
   const faces=[],steps=124,sides=44,rings=[];
   function point(u,a){
    const x=(u-.5)*30,f=x*.25,adv=f-t*.34,ca=Math.cos(a),sa=Math.sin(a);
    const center=1.8*Math.sin(f-.24)+.42*Math.sin(f*1.6+.9)+.045*x+.25*Math.sin(adv*1.55)+.08*Math.sin(f*2.3-t*.55);
    const z=.85*Math.cos(f+.35)+.23*Math.sin(adv*1.3);
    const twist=1.02*Math.sin(f*.83-.22)+.39*Math.cos(f*1.52+.3)+.12*Math.sin(adv);
    const width=2.46+.40*Math.cos(f*1.12+.7)+.17*Math.sin(adv*1.2);
    const q1=(ca-.38-.18*Math.sin(f*.91-t*.21))/.47,q2=(ca+.46-.22*Math.cos(f*.77+t*.19))/.50;
    const bend=(1.18+.48*Math.sin(f*.93+.8))*Math.exp(-q1*q1)-(.91+.34*Math.cos(f*.79-.2))*Math.exp(-q2*q2);
    const depth=bend+(.39+.23*(1-ca*ca))*sa+.18*ca*Math.sin(f*1.4+.4);
    const y=width*ca+.24*Math.sin(a*2+f*1.1);
    return [x+.72*ca*Math.sin(f*.72+.4),center+y*Math.cos(twist)-depth*Math.sin(twist),z+y*Math.sin(twist)+depth*Math.cos(twist)];
   }
   function normalAt(u,a){
    const p=point(u+.0004,a),q=point(u-.0004,a),r=point(u,a+.001),s=point(u,a-.001);
    const X=p.map((v,i)=>v-q[i]),Y=r.map((v,i)=>v-s[i]);
    const n=[Y[1]*X[2]-Y[2]*X[1],Y[2]*X[0]-Y[0]*X[2],Y[0]*X[1]-Y[1]*X[0]];
    const l=Math.hypot(...n)||1;return n.map(x=>x/l);
   }
   for(let i=0;i<=steps;i++){
    const u=-.52+i/steps*2.04,ring=[];
    for(let j=0;j<sides;j++)ring.push(project3D(point(u,j*Math.PI*2/sides),w,h));
    rings.push(ring);
   }
   for(let i=0;i<steps;i++)for(let j=0;j<sides;j++){
    const u=-.52+(i+.5)/steps*2.04,a=(j+.5)*Math.PI*2/sides,f=u*Math.PI*2,l=(j+1)%sides;
    const p=[rings[i][j],rings[i+1][j],rings[i+1][l],rings[i][l]];
    const n=normalAt(u,a),dot=n[2];if(dot<0)n.forEach((v,k)=>n[k]=-v);
    const reflect=[2*n[2]*n[0],2*n[2]*n[1],2*n[2]*n[2]-1];
    const spec=Math.pow(Math.max(0,reflect[0]*-.42+reflect[1]*.58+reflect[2]*.69),10);
    const blue=Math.pow(Math.max(0,reflect[0]*.65+reflect[1]*-.35+reflect[2]*.67),8);
    const v=clamp(5+218*spec,0,245);
    faces.push({p,z:p.reduce((s,x)=>s+x[2],0)/4,c:"rgb("+Math.round(clamp(v+blue*160*accent[0],0,255))+","+Math.round(clamp(v+blue*160*accent[1],0,255))+","+Math.round(clamp(v+blue*160*accent[2],0,255))+")"});
   }
   faces.sort((a,b)=>a.z-b.z);
   for(const face of faces){const p=face.p;ctx.beginPath();ctx.moveTo(p[0][0],p[0][1]);for(let i=1;i<4;i++)ctx.lineTo(p[i][0],p[i][1]);ctx.closePath();ctx.fillStyle=face.c;ctx.fill();ctx.strokeStyle=face.c;ctx.lineWidth=.6;ctx.stroke();}
   surface.classList.add("ke-ready");recordMotion(t,++frames);
  }
  if(!reduced.matches)raf=scheduleFrame(render);
 }
 function start(){if(!raf&&!document.hidden){last=-1e9;raf=scheduleFrame(render);}}
 function stop(){if(raf)cancelScheduledFrame(raf);raf=0;}
 function center(){targetX=0;targetY=0;}
 window.addEventListener("pointermove",e=>{if(!reduced.matches){targetX=clamp(e.clientX/Math.max(1,innerWidth)*2-1,-1,1);targetY=clamp(1-e.clientY/Math.max(1,innerHeight)*2,-1,1);}},{passive:true});
 document.documentElement.addEventListener("pointerleave",center,{passive:true});window.addEventListener("blur",center);
 window.addEventListener("resize",()=>{resize();start();},{passive:true});
 document.addEventListener("visibilitychange",()=>{if(document.hidden){stop();center();}else start();});
 if(reduced.addEventListener)reduced.addEventListener("change",()=>{stop();start();});
 window.addEventListener("pagehide",stop);window.addEventListener("pageshow",start);
 watchForecast(start);resize();start();
}
let gl;
try{gl=canvas.getContext("webgl",{alpha:false,depth:true,antialias:true,stencil:false,powerPreference:"high-performance",preserveDrawingBuffer:false});}catch(_){startSoftware3D("WebGL context creation threw");return;}
if(!gl){startSoftware3D("WebGL context unavailable");return;}
const VS=`
attribute vec3 position;
attribute vec3 normal;
attribute vec3 tangent;
attribute vec2 uv;
uniform mat4 vp;
uniform float mirrorPass;
uniform float backdrop;
uniform float time;
uniform vec2 pointer;
uniform vec4 wake;
uniform float fluid[32];
uniform float phase;
varying vec3 world;
varying vec3 norm;
varying vec3 along;
varying vec2 tex;
// A single continuously folded, closed cross-section. Parameters are
// longitudinal material coordinate and azimuth; no rigid-body animation.
float viscousHeight(float x){
 float k=clamp((x+16.)*(31./32.),0.,30.999);
 int i=int(floor(k));float t=fract(k);
 // Smooth interpolation avoids visible normal discontinuities between cells.
 float a=fluid[i>0?i-1:0],b=fluid[i],c=fluid[i+1],d=fluid[i<30?i+2:31];
 return .5*((2.*b)+(-a+c)*t+(2.*a-5.*b+4.*c-d)*t*t+(-a+3.*b-3.*c+d)*t*t*t);
}
// A single continuous loft. Three broad sculpted folds have independent
// longitudinal paths, so reflections do not follow parallel corrugations.
float bell(float x){return exp(-x*x);}
vec3 sculptedLoft(float x,float k,float phaseTime){
 float t=phaseTime;
 float center=1.05*bell((x+12.)/4.8)-1.60*bell((x+5.1)/4.7)+1.75*bell((x-4.7)/5.5)+.68*smoothstep(0.,12.,x);
 center+=.23*sin(x*.46-t*.58)+.12*sin(x*.78-t*.87);
 float width=2.35+.48*bell((x+5.)/5.)+.38*bell((x-9.)/5.)+.18*sin(x*.21+.9);
 float curl=.78*sin(x*.20+.35)+.31*sin(x*.36-.4)+.07*sin(x*.32-t*.51);
 float r1=-.56+.20*sin(x*.42-.6)+.10*sin(x*.66-t*.32);
 float r2=.06+.21*sin(x*.32+1.8);
 float r3=.58+.12*sin(x*.55+.3);
 float A=bell((k-r1)/(.25+.06*bell(x*.17)));
 float B=bell((k-r2)/(.29+.06*sin(x*.23+1.)));
 float C=bell((k-r3)/(.22+.07*bell((x-5.)*.20)));
 float depth=(1.05+.64*bell((x+6.)*.19))*A-(.70+.78*bell((x-1.)*.20))*B+(.48+1.10*bell((x-5.)*.20))*C;
 depth+=.55*k*sin(x*.32+.9)+.22*sin(x*.58-k*3.2-t*.60);
 float y=width*k+.36*k*k*sin(x*.29-.7);
 float cs=cos(curl),sn=sin(curl);
 float z=2.55*sin(x*.18-.7)+.32*sin(x*.44-t*.42)-.095*x;
 return vec3(x+.75*k*sin(x*.31+.7)+.26*k*k*sin(x*.5),center+y*cs-depth*sn,z+y*sn+depth*cs);
}
// Projected contour guard: progressively remove depth folds in the far right
// continuation, preserving the centre and a rounded, nonzero cross-section.
vec3 stabilizeRightContour(vec3 p,float x,float k,float a){
 float w=smoothstep(8.,18.,x);
 vec3 target=vec3(x,p.y,-1.8+.03*(x-18.)+.32*k+.10*sin(a));
 return mix(p,target,w);
}
vec3 liquidDeform(vec2 st){
 float a=st.y*6.28318530718,x=(st.x-.5)*30.,k=cos(a);
 vec3 p=sculptedLoft(x,k,time);
 p.z+=sin(a)*(.20+.045*(1.-k*k));
 float h=viscousHeight(x);
 p.y+=h*.10;p.z+=h*.05;
 p=stabilizeRightContour(p,x,k,a);
 p.y-=.22;
 return p;
}
void main(){
 tex=uv;
 if(backdrop>1.5){world=position;norm=normal;along=tangent;gl_Position=vp*vec4(position,1.);return;}
 if(backdrop>.5){world=position;norm=normal;along=tangent;gl_Position=vec4(position.xy,.99999,1.);return;}
 vec3 p=liquidDeform(uv);
 vec3 dt=liquidDeform(uv+vec2(.00035,0.))-liquidDeform(uv-vec2(.00035,0.));
 vec3 da=liquidDeform(uv+vec2(0.,.00035))-liquidDeform(uv-vec2(0.,.00035));
 world=p; norm=normalize(cross(da,dt)); along=normalize(dt);
 if(mirrorPass>.5){world.y=-6.4-world.y;norm.y=-norm.y;along.y=-along.y;}
 gl_Position=vp*vec4(world,1.);
}
`;
const FS=`
precision highp float;
uniform vec3 eye;
uniform vec3 accentLight;
uniform float mirrorPass;
uniform vec2 viewport;
uniform float geometryPass;
uniform mat3 viewRotation;
uniform float backdrop;
uniform float phase;
uniform float time;
uniform vec2 pointer;
uniform vec4 wake;
uniform float alloy;
varying vec3 world;
varying vec3 norm;
varying vec3 along;
varying vec2 tex;
float hash(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
// Reflection radiance is sampled from a real mipmapped 3D environment
// cubemap. Color does not depend on the mesh's UV coordinates.
uniform samplerCube studioMap;
uniform sampler2D hallShadowMap;
uniform mat4 hallShadowVP;
uniform float hallShadowPass;
uniform float hallShadowEnabled;
float hallDepth(vec2 p){vec2 d=texture2D(hallShadowMap,p).rg;return (floor(d.x*255.+.5)*256.+floor(d.y*255.+.5))/65535.;}
float hallCompare(vec2 p,float z){return smoothstep(z-.0011,z+.0011,hallDepth(p));}
float filteredHallCompare(vec2 uv,float z){
 vec2 pixel=uv*1024.-.5,base=floor(pixel),f=fract(pixel);
 vec2 a=(base+.5)/1024.,d=vec2(1./1024.,0.);
 return mix(mix(hallCompare(a,z),hallCompare(a+d,z),f.x),mix(hallCompare(a+d.yx,z),hallCompare(a+d+d.yx,z),f.x),f.y);
}
float hallShadowVisibility(vec3 p,vec3 n){
 if(hallShadowEnabled<.5)return 1.;
 vec4 clip=hallShadowVP*vec4(p+n*.028,1.);vec3 q=clip.xyz/clip.w*.5+.5;
 if(q.x<=.003||q.x>=.997||q.y<=.003||q.y>=.997||q.z<=0.||q.z>=1.)return 1.;
 float bias=.0008+.0012*(1.-abs(dot(n,normalize(vec3(-24.,31.,48.)))));
 float visible=0.;
 for(int i=0;i<2;i++)for(int j=0;j<2;j++)visible+=filteredHallCompare(q.xy+(vec2(float(i),float(j))-.5)*4./1024.,q.z-bias);
 return visible*.25;
}
vec3 studio(vec3 p,vec3 r,float roughness){
 float a=.055*sin(time*.31)+pointer.x*.055;
 float b=.045*cos(time*.27)+pointer.y*.038;
 mat3 Y=mat3(cos(a),0.,-sin(a),0.,1.,0.,sin(a),0.,cos(a));
 mat3 X=mat3(1.,0.,0.,0.,cos(b),sin(b),0.,-sin(b),cos(b));
 vec3 ray=Y*X*r;
 // Radiance was stored using square-root encoding to retain dark detail.
 vec4 enc=textureCube(studioMap,ray,roughness*20.);
 return enc.rgb*enc.rgb*4.+accentLight*enc.a*enc.a*4.;
}
vec3 film(vec3 c){c=max(c,vec3(0.));return clamp((c*(2.51*c+.03))/(c*(2.43*c+.59)+.14),0.,1.);}
vec3 roomRadiance(vec2 p){
 vec2 q=(p-vec2(-.26,.12)-pointer*.035)*vec2(.82,1.08);
 vec2 h=(p-vec2(.66,-.08))*vec2(1.1,1.6);
 float veil=exp(-dot(q,q)*2.0);
 float bounce=exp(-dot(h,h)*3.1);
 return vec3(.009,.010,.013)+vec3(.026,.028,.033)*veil+accentLight*(.017*veil+.011*bounce);
}
vec2 octEncode(vec3 n){
 n/=abs(n.x)+abs(n.y)+abs(n.z);
 vec2 f=n.xy;
 if(n.z<0.)f=(1.-abs(f.yx))*vec2(f.x>=0.?1.:-1.,f.y>=0.?1.:-1.);
 return f*.5+.5;
}
float grain3(vec3 p){return fract(sin(dot(p,vec3(127.1,311.7,74.7)))*43758.5453);}
float concreteNoise(vec3 p){
 vec3 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);
 return mix(mix(mix(grain3(i),grain3(i+vec3(1,0,0)),f.x),mix(grain3(i+vec3(0,1,0)),grain3(i+vec3(1,1,0)),f.x),f.y),mix(mix(grain3(i+vec3(0,0,1)),grain3(i+vec3(1,0,1)),f.x),mix(grain3(i+vec3(0,1,1)),grain3(i+vec3(1,1,1)),f.x),f.y),f.z);
}
float softPulse(float x,float w){return exp(-x*x/max(w*w,.00001));}
float weatheredConcrete(vec3 p){
 float aggregate=concreteNoise(p*9.5),cloud=concreteNoise(p*.68);
 float runoff=concreteNoise(vec3(p.x*3.4,p.y*.24,p.z*3.4));
 float pores=smoothstep(.66,.94,aggregate);
 float stains=smoothstep(.43,.76,runoff)*smoothstep(.25,.80,cloud);
 float erosion=concreteNoise(p*2.7);float streak=concreteNoise(vec3(p.x*7.5,p.y*.12,p.z*7.5));
 return clamp(.23+.56*cloud+.25*aggregate+.18*erosion-.36*pores-.38*stains-.17*streak,.13,1.05);
}
float formTie(vec2 p){vec2 q=mod(p+vec2(1.15,.8),vec2(2.3,1.6))-vec2(1.15,.8);return 1.-smoothstep(.035,.075,length(q));}
vec3 architecturalFog(vec3 c,float depth){
 vec3 haze=vec3(.011,.012,.015)+accentLight*.008;
 return mix(c,haze,1.-exp(-max(depth-14.,0.)*.019));
}
// Lighting is anchored to the real pier faces and their recessed fixtures.
float galleryPierZ(int i){
 if(i==0)return 4.2;if(i==1)return 2.;if(i==2)return -.5;
 if(i==3)return -14.;if(i==4)return -32.;return -56.;
}
// Grazing illumination along the exposed front face of each concrete return.
// The rear of each bay remains unlit rather than receiving uniform ambient fill.
vec3 grazingGalleryLight(vec3 p,vec3 n){
 vec3 col=vec3(0.);
 for(int i=0;i<6;i++){
  float z=galleryPierZ(i)+.72;
  float dx=abs(abs(p.x)-15.65),dz=abs(p.z-z),h=max(p.y+3.2,0.);
  vec3 color=mod(float(i),2.)>.5?vec3(.95,.97,1.):accentLight;
  float onFace=smoothstep(.25,.95,n.z)*exp(-dz*11.);
  float grazing=exp(-dx*1.9-h*.66)*onFace;
  float penumbra=exp(-dx*.72-h*.49)*onFace;
  col+=color*(grazing*(mod(float(i),2.)>.5?.34:.42)+penumbra*.055);
 }
 return col;
}
vec3 fixtureRadiance(vec3 p,vec3 n){
 vec3 col=vec3(0.);
 for(int i=0;i<6;i++){
  float z=galleryPierZ(i)+.72;
  vec3 lamp=vec3(sign(p.x)*15.65,-3.12,z),delta=lamp-p;
  float nd=.18+.82*max(dot(n,normalize(delta+vec3(0.,.03,0.))),0.);
  vec3 light=mod(float(i),2.)> .5?vec3(.95,.97,1.):accentLight;
  col+=light*nd*1.15*exp(-length(delta)*1.45);
 }
 return col;
}
// Colored spill from the recessed physical floor joints.
vec3 floorJointRadiance(vec3 p){
 float dx=abs(mod(p.x+1.5,3.)-1.5),dz=abs(mod(p.z+1.5,3.)-1.5);
 float xMask=1.-step(.1,mod(floor((p.x+1.5)/3.)+1.,3.));
 float zMask=1.-step(.1,mod(floor((p.z+1.5)/3.)+1.,2.));
 float light=max(exp(-dx*12.)*xMask,exp(-dz*12.)*zMask);
 float neutral=max(exp(-dx*18.)*(1.-xMask),exp(-dz*18.)*(1.-zMask));
 return (accentLight*light*.034+vec3(.78,.83,.88)*neutral*.012)*(.40+.60*exp(-abs(p.z-6.)*.055));
}
// Closest point on a finite vertical light segment to the reflected floor ray.
float reflectedFixture(vec3 p,vec3 r,vec3 lamp,float height,float rough){
  float denom=r.z;
 float t=(lamp.z-p.z)*denom/(denom*denom+.0004);
 if(t<=0.||t>120.)return 0.;
 vec3 hit=p+r*t;
 float dx=hit.x-lamp.x,dy=hit.y-clamp(hit.y,lamp.y,lamp.y+height);
 float spread=.065+rough*t;
 return exp(-dx*dx/(spread*spread)-dy*dy/(spread*spread*3.))*exp(-t*.035);
}
// Integrate a periodic light strip over the pixel footprint, rather than
// rasterizing a subpixel emissive polygon that can vanish between samples.
float stripIntegral(float x,float period,float width){
 float q=(x+width*.5)/period;
 return floor(q)*width+clamp(fract(q)*period,0.,width);
}
float periodicStripCoverage(float x,float period,float width,float footprint){
 float h=max(footprint,.0001)*.5;
 return clamp((stripIntegral(x+h,period,width)-stripIntegral(x-h,period,width))/(2.*h),0.,1.);
}
vec4 filteredFloorLights(vec3 p,float dist){
 // Analytic pixel footprint for the level, lens-shifted architectural camera.
 float depth=max(eye.z-p.z,.1),height=max(eye.y-p.y,.1);
 float pixel=2.*depth*tan(.83*.5)/max(viewport.y,1.);
 float wz=min(150.,pixel*depth/height);
 float wx=min(150.,pixel+pixel*abs(p.x-eye.x)/height);
 float allX=periodicStripCoverage(p.x,3.,.044,wx);
 float allZ=periodicStripCoverage(p.z,3.,.044,wz);
 float redX=periodicStripCoverage(p.x+3.,9.,.044,wx);
 float redZ=periodicStripCoverage(p.z+3.,6.,.044,wz);
 float whiteX=max(0.,allX-redX)*.64;
 float whiteZ=max(0.,allZ-redZ)*.64;
 float a=1.-(1.-redX)*(1.-redZ),w=1.-(1.-whiteX)*(1.-whiteZ);
 float coverage=a+w*(1.-a);
 vec3 lit=(accentLight*a+vec3(.76,.81,.87)*w*(1.-a))/max(coverage,.0001);
 float fade=.35+.65*exp(-abs(p.z-6.)*.055);
 return vec4(architecturalFog(pow(film(lit*.50*fade),vec3(.4545)),dist),coverage);
}
vec3 floorFixtureReflection(vec3 p,vec3 r){
 vec3 result=vec3(0.);
 for(int i=0;i<6;i++){
  float z=galleryPierZ(i)+.72;
  vec3 light=mod(float(i),2.)>.5?vec3(.95,.97,1.):accentLight;
  for(int j=0;j<2;j++){
   float sx=float(j)*2.-1.;vec3 lamp=vec3(sx*15.65,-3.18,z);
   float height=mod(float(i),2.)>.5?2.13:1.33;
   float wear=concreteNoise(vec3(p.x*2.2,0.,p.z*3.8));
   float core=reflectedFixture(p,r,lamp,height,.012+.012*wear);
   float skirt=reflectedFixture(p,r,lamp,height,.045+.019*wear);
   result+=light*(core*3.2+skirt*.32);
  }
 }
 return result;
}
vec4 architectureMaterial(vec3 p,vec3 n){
 float dist=length(eye-p);
 if(alloy>6.5)return filteredFloorLights(p,dist);
 if(alloy>5.5){
  float fade=.35+.65*exp(-abs(p.z-6.)*.055);
  return vec4(architecturalFog(pow(film(vec3(.075,.083,.095)*fade),vec3(.4545)),dist),1.);
 }
 if(alloy>4.5){
  float fade=.40+.60*exp(-abs(p.z-6.)*.055);
  return vec4(architecturalFog(pow(film(accentLight*.24*fade),vec3(.4545)),dist),1.);
 }
 if(alloy>3.5)return vec4(architecturalFog(vec3(.012,.013,.015),dist),1.);
 if(alloy>2.5)return vec4(architecturalFog(pow(film(accentLight*4.4),vec3(.4545)),dist),1.);
 if(alloy>1.5)return vec4(architecturalFog(vec3(.995,.995,1.),dist),1.);
 float side=abs(p.x);
 float coarse=concreteNoise(p*1.9),mid=concreteNoise(p*7.),fine=concreteNoise(p*16.);
 float textureFactor=.55+.36*coarse+.24*mid+.17*fine;
 vec3 bounce=fixtureRadiance(p,n);
 float visibility=hallShadowVisibility(p,n);
 // Contact occlusion at the floor and the inside edges of the massive wall returns.
 float nearestPier=100.;for(int i=0;i<6;i++)nearestPier=min(nearestPier,abs(p.z-galleryPierZ(i)));
 float contact=exp(-abs(side-15.)*1.4)*exp(-max(nearestPier-.69,0.)*2.5);
 float key=max(dot(n,normalize(vec3(-24.,31.,48.))),0.);
 float corner=1.-.82*exp(-max(0.,21.8-side)*.8);
 if(alloy>.5){
  vec3 v=normalize(eye-p),r=reflect(-v,n);
  // Fine directional polish rather than a perfectly smooth mirror.
  float streak=concreteNoise(vec3(p.x*9.,0.,p.z*1.3));
  // Roughness broadens the lobe; never jitter the reflection ray per pixel.
  r=normalize(r);
  float floorFresnel=.18+.82*pow(1.-max(dot(v,n),0.),3.);
  vec3 reflected=floorFixtureReflection(p,r);
  float t=(8.2-p.y)/max(r.y,.0001);vec3 hit=p+r*t;
  float ceiling=softPulse(abs(hit.x)-5.4,.065+.009*t)*exp(-max(0.,abs(hit.z+12.)-24.)*.4);
  reflected+=vec3(.9,.94,1.)*ceiling*.035;
  float tile=grain3(vec3(floor(p.x/3.),0.,floor(p.z/3.)));
  float polish=.62+.38*streak;
  float stone=concreteNoise(vec3(p.x*3.,0.,p.z*6.));
  float stoneWear=.45+.34*concreteNoise(p*1.7)+.21*concreteNoise(p*13.);
  polish*=.60+.40*stoneWear;
  vec3 col=vec3(.006,.0065,.0075)*textureFactor*(.45+.75*tile)*(.42+.72*stone)*stoneWear+bounce*.72+reflected*floorFresnel*polish*1.15;
  col+=vec3(.009,.010,.012)*visibility*key*textureFactor;
  col*=mix(.22,1.,visibility)*mix(1.,.38,contact);
  col+=floorJointRadiance(p)*(.55+.45*streak);
  col+=vec3(.018)*max(0.,1.-n.y)*(.4+.6*tile);
  return vec4(architecturalFog(pow(film(col),vec3(.4545)),dist),.94);
 }
 // Deep shadows in the bays and directional neutral light on the structural faces.
 vec2 panelUV=abs(n.x)>.5?p.zy:p.xy;
 float castSeam=1.-smoothstep(.010,.036,abs(mod(p.y+1.5,3.)-1.5));
 float wallSeam=1.-smoothstep(.010,.036,abs(mod(panelUV.x+2.25,4.5)-2.25));
 float facing=max(dot(n,normalize(vec3(-sign(p.x)*.72,-.25,.65))),0.);
 float recess=abs(n.x)>.5?mix(.08,1.,smoothstep(0.,4.,21.8-side)):1.;
 float upper=exp(-abs(p.y-6.2)*.28);
 float patch=concreteNoise(vec3(p.x*.42,p.y*.8,p.z*.65));
 vec3 col=vec3(.0008,.0009,.0011)*textureFactor*corner*recess;
 col+=vec3(.043,.046,.051)*textureFactor*key*visibility*recess;
 col+=vec3(.008,.009,.011)*upper*(.08+.92*facing)*recess*(.65+.7*patch)*mix(.09,1.,visibility);
 float upperSpot=exp(-((side-15.5)/2.8)*((side-15.5)/2.8)-((p.z-4.2)/3.2)*((p.z-4.2)/3.2))*smoothstep(.1,3.1,p.y);
 col+=vec3(.060,.063,.068)*upperSpot*(.15+.85*facing)*textureFactor*mix(.10,1.,visibility);
 // Overhead slab undersides remain near-black; lit vertical faces keep relief.
 col*=mix(.30,1.,smoothstep(-.95,-.15,n.y));
 col*=corner*mix(1.,.42,contact*exp(-max(p.y+3.2,0.)*2.));
 col+=bounce*(.50+.30*textureFactor)+grazingGalleryLight(p,n);
 // Exposed upper faces catch a broad neutral bounce, not the recess interiors.
 float faceFill=smoothstep(.3,.95,n.z)*smoothstep(4.,5.3,p.y)*exp(-abs(side-16.)*.18);
 col+=vec3(.043,.046,.050)*faceFill*textureFactor;
 col*=weatheredConcrete(p);
 col*=.76+.24*smoothstep(-3.2,-2.95,p.y);
 col*=1.-.52*max(castSeam,wallSeam);col*=1.-.55*formTie(panelUV);
 return vec4(architecturalFog(pow(film(col),vec3(.4545)),dist),1.);
}

void main(){
 if(hallShadowPass>.5){
  // Cutaway roof: the virtual photographic key is inside the hall.
  if(backdrop>1.5&&world.y>8.19)discard;
  float bits=floor(gl_FragCoord.z*65535.);
  gl_FragColor=vec4(floor(bits/256.)/255.,mod(bits,256.)/255.,0.,1.);return;
 }
 if(mirrorPass>.5&&world.y>=-3.2)discard;
 if(backdrop>1.5){gl_FragColor=architectureMaterial(world,normalize(norm));return;}
 if(backdrop>.5){gl_FragColor=vec4(roomRadiance(world.xy),1.);return;}
 vec3 n=normalize(norm),t=normalize(along),v=normalize(eye-world);
 if(dot(n,v)<0.)n=-n;
 if(geometryPass>.5){
  vec3 vn=normalize(viewRotation*n);
  float d=clamp(-(viewRotation*(world-eye)).z,.001,63.999);
  float depthBits=floor(d*1024.);
  gl_FragColor=vec4(octEncode(vn),floor(depthBits/256.)/255.,mod(depthBits,256.)/255.);return;
 }
 vec3 r=reflect(-v,n);
 if(mirrorPass>.5)r.y=-r.y;
 float fres=pow(1.-max(dot(n,v),0.),5.);
 float metalPatina=concreteNoise(vec3(world.x*.85,world.y*2.7,world.z*2.7));
 float microWear=concreteNoise(vec3(world.x*2.1,world.y*18.,world.z*18.));
 float roughness=.025+.036*metalPatina+.012*microWear;
 // Neutral black chrome. All colored radiance comes from the studio rig.
 vec3 conductor=mix(vec3(.53,.55,.59)*(.78+.22*metalPatina),vec3(.96),fres);
 vec3 c=studio(world,r,roughness)*conductor;
 // Occlusion of the directional key and upper reflected environment, not a painted shadow.
 vec3 shadowPoint=world,shadowNormal=n;
 if(mirrorPass>.5){shadowPoint.y=-6.4-shadowPoint.y;shadowNormal.y=-shadowNormal.y;}
 float shadow=hallShadowVisibility(shadowPoint,shadowNormal);
 c*=mix(.34,1.,shadow);
 c=pow(film(c),vec3(.4545));
 // Depth-dependent aerial perspective shares the exact surrounding room color.
 float depth=length(eye-world);
 float transmittance=exp(-max(0.,depth-10.)*.012);
 vec3 room=roomRadiance(gl_FragCoord.xy/viewport*2.-1.);
 c=mix(room,c,transmittance);
 if(mirrorPass>.5)c=mix(room,c,.54);
 c+=(hash(gl_FragCoord.xy)-.5)*.0012;
 gl_FragColor=vec4(clamp(c,0.,1.),1.);
}
`;
function compile(type,source){
 const sh=gl.createShader(type);gl.shaderSource(sh,source);gl.compileShader(sh);
 if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS)){console.warn("Liquid Chrome shader:",gl.getShaderInfoLog(sh));gl.deleteShader(sh);return null;}
 return sh;
}
const vs=compile(gl.VERTEX_SHADER,VS),fs=compile(gl.FRAGMENT_SHADER,FS);
if(!vs||!fs){if(vs)gl.deleteShader(vs);if(fs)gl.deleteShader(fs);startSoftware3D("WebGL shader compile failed");return;}
const program=gl.createProgram();gl.attachShader(program,vs);gl.attachShader(program,fs);gl.linkProgram(program);gl.deleteShader(vs);gl.deleteShader(fs);
if(!gl.getProgramParameter(program,gl.LINK_STATUS)){console.error("KalshiEdge 3D link:",gl.getProgramInfoLog(program));gl.deleteProgram(program);startSoftware3D("WebGL program link failed");return;}
gl.useProgram(program);
const attr=Object.fromEntries(["position","normal","tangent","uv"].map(n=>[n,gl.getAttribLocation(program,n)]));
const uni=Object.fromEntries(["vp","backdrop","time","pointer","phase","eye","alloy","wake","fluid[0]","studioMap","viewport","geometryPass","viewRotation","accentLight","mirrorPass","hallShadowMap","hallShadowVP","hallShadowPass","hallShadowEnabled"].map(n=>[n,gl.getUniformLocation(program,n)]));
const clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
const mix=(a,b,t)=>a+(b-a)*t;
const add=(a,b)=>a.map((x,i)=>x+b[i]);
const sub=(a,b)=>a.map((x,i)=>x-b[i]);
const mul=(a,s)=>a.map(x=>x*s);
const dot=(a,b)=>a.reduce((s,x,i)=>s+x*b[i],0);
const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const unit=a=>mul(a,1/(Math.hypot(...a)||1));
function upload(vertices,indices){
 const vb=gl.createBuffer(),ib=gl.createBuffer();
 gl.bindBuffer(gl.ARRAY_BUFFER,vb);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(vertices),gl.STATIC_DRAW);
 gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ib);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,new Uint16Array(indices),gl.STATIC_DRAW);
 return {vb,ib,count:indices.length};
}
/* One indexed, closed cross-section surface, generated entirely by the GPU. */
function ribbonMesh(){
 const v=[],ind=[],rows=464,sides=136,pad=6,total=rows+2*pad;
 for(let i=0;i<=total;i++){
  const ring=i-pad;
  const u=ring<0?-.52+ring*.14:ring>rows?1.52+(ring-rows)*.14:-.52+ring/rows*2.04;
  for(let j=0;j<=sides;j++)v.push(0,0,0,0,0,1,1,0,0,u,j/sides);
 }
 for(let i=0;i<total;i++)for(let j=0;j<sides;j++){
  const a=i*(sides+1)+j,b=a+sides+1;ind.push(a,b,a+1,a+1,b,b+1);
 }
 return upload(v,ind);
}
const bg=upload([-1,-1,0,0,0,1,1,0,0,0,0, 3,-1,0,0,0,1,1,0,0,1,0, -1,3,0,0,0,1,1,0,0,0,1],[0,1,2]);
const hero=ribbonMesh();
// Indexed architectural geometry in the SAME view/projection as the metal.
function buildBrutalistRoom(){
 function batch(){const v=[],i=[];return {quad(p,n){const b=v.length/11;for(let j=0;j<4;j++)v.push(...p[j],...n,1,0,0,j%2,j>1?1:0);i.push(b,b+1,b+2,b,b+2,b+3);},box(x0,y0,z0,x1,y1,z1){
  this.quad([[x0,y0,z0],[x1,y0,z0],[x1,y1,z0],[x0,y1,z0]],[0,0,-1]);
  this.quad([[x0,y0,z1],[x0,y1,z1],[x1,y1,z1],[x1,y0,z1]],[0,0,1]);
  this.quad([[x0,y0,z0],[x0,y1,z0],[x0,y1,z1],[x0,y0,z1]],[-1,0,0]);
  this.quad([[x1,y0,z0],[x1,y0,z1],[x1,y1,z1],[x1,y1,z0]],[1,0,0]);
  this.quad([[x0,y0,z0],[x0,y0,z1],[x1,y0,z1],[x1,y0,z0]],[0,-1,0]);
  this.quad([[x0,y1,z0],[x1,y1,z0],[x1,y1,z1],[x0,y1,z1]],[0,1,0]);
 },upload(){return upload(v,i);}};}
 const solid=batch(),floor=batch(),white=batch(),accent=batch(),joints=batch(),jointLights=batch(),jointWhite=batch();
 const hallFloor=-3.2;
 const floorLightPlane=batch();
 floorLightPlane.quad([[-30,hallFloor+.025,-81],[-30,hallFloor+.025,21],[30,hallFloor+.025,21],[30,hallFloor+.025,-81]],[0,1,0]);
 // Separate beveled slabs, recessed grout and luminous diffusers, batched by material.
 function buildTiledFloor(){
  const gap=.075,bevel=.025,drop=.018,step=3;
  function horizontal(out,x0,z0,x1,z1,y){out.quad([[x0,y,z0],[x0,y,z1],[x1,y,z1],[x1,y,z0]],[0,1,0]);}
  for(let x=-30;x<30;x+=step)for(let z=-81;z<21;z+=step){
   const l=x+gap/2,r=x+step-gap/2,b=z+gap/2,f=z+step-gap/2,y=hallFloor;
   const top=[[l+bevel,y,b+bevel],[l+bevel,y,f-bevel],[r-bevel,y,f-bevel],[r-bevel,y,b+bevel]];
   const rim=[[l,y-drop,b],[l,y-drop,f],[r,y-drop,f],[r,y-drop,b]];
   floor.quad(top,[0,1,0]);
   const ns=[[-.57,.82,0],[0,.82,.57],[.57,.82,0],[0,.82,-.57]];
   for(let i=0;i<4;i++){const j=(i+1)%4;floor.quad([rim[i],rim[j],top[j],top[i]],ns[i]);}
  }
  for(let x=-30;x<=30;x+=step){
   horizontal(joints,x-gap/2,-81,x+gap/2,21,hallFloor-.055);
   if(((x/step+1)%3+3)%3===0)horizontal(jointLights,x-.022,-81,x+.022,21,hallFloor-.006);
   else horizontal(jointWhite,x-.014,-81,x+.014,21,hallFloor-.006);
  }
  for(let z=-81;z<=21;z+=step)for(let x=-30;x<30;x+=step){
   horizontal(joints,x+gap/2,z-gap/2,x+step-gap/2,z+gap/2,hallFloor-.055);
   if(((z/step+1)%2+2)%2===0)horizontal(jointLights,x+gap/2,z-.022,x+step-gap/2,z+.022,hallFloor-.006);
   else horizontal(jointWhite,x+gap/2,z-.014,x+step-gap/2,z+.014,hallFloor-.006);
  }
 }
 buildTiledFloor();
 // Monumental open gallery: large rectangular openings framed by a single continuous lintel.
 const hallCeiling=8.2;
 solid.box(-29,hallCeiling,-80,29,9.2,22);solid.box(-29,hallFloor,-80,29,hallCeiling,-79.5);
 const pierDepths=[4.2,2,-.5,-14,-32,-56];
 function portalWall(side,z,wing){
  // One solid return per bay, with its top flush to the lintel underside.
  wing(15.0,hallFloor,z-.69,21.8,5.3,z+.69);
 }
 for(const side of [-1,1]){
  function wing(x0,y0,z0,x1,y1,z1){solid.box(Math.min(side*x0,side*x1),y0,z0,Math.max(side*x0,side*x1),y1,z1);}
  wing(21.8,hallFloor,-79.5,22.5,hallCeiling,22);
  wing(15.0,5.3,-79.5,21.8,hallCeiling,22);
  for(const z of pierDepths){
   portalWall(side,z,wing);
   const x=side*15.65;
   const fixture=pierDepths.indexOf(z)%2===1?white:accent;
   fixture.box(x-.018,hallFloor+.015,z+.705,x+.018,pierDepths.indexOf(z)%2===1?-1.05:-1.85,z+.735);
  }
 }
 for(const x of [-5.4,5.4])white.box(x-.065,hallCeiling-.08,-76,x+.065,hallCeiling-.035,20);
 return {solid:solid.upload(),floor:floor.upload(),white:white.upload(),accent:accent.upload(),joints:joints.upload(),jointLights:jointLights.upload(),jointWhite:jointWhite.upload(),floorLightPlane:floorLightPlane.upload()};
}
const room=buildBrutalistRoom();

// Build an offline, linear-light studio environment. The RGB texture uses
// sqrt(radiance/4) encoding, preserving HDR highlights in WebGL 1.
function createStudioMap(){
 const n=256,tex=gl.createTexture(),target=gl.TEXTURE_CUBE_MAP;
 gl.activeTexture(gl.TEXTURE0);gl.bindTexture(target,tex);
 const lamps=[
  [[-.45,.72,.65],.44,.17,[2.55,2.68,2.85]],
  [[-.45,.72,.65],.80,.43,[.10,.13,.18]],
  [[.53,-.49,.76],.34,.20,[1.25,1.32,1.43]],
  [[.53,-.49,.76],.69,.46,[.06,.07,.095]],
  [[.32,.76,-.57],.36,.25,[1.65,1.75,1.88]],
  [[-.86,-.17,-.48],.21,.52,[.58,.65,.73]],
  [[.08,.97,.17],.35,.23,[.60,.71,.88]],
  [[-.63,-.32,.72],.30,.25,[.004,.20,.85]],
  [[.83,.20,.52],.28,.36,[.002,.20,.78]],
  [[-.22,.16,-.96],.44,.29,[.003,.11,.33]],
  [[.12,-.85,-.53],.56,.36,[.002,.055,.18]]
 ].map(([dir,w,h,color])=>{const d=unit(dir),right=unit(cross([0,1,0],d));return {d,right,up:cross(d,right),w,h,color};});
 const cacheKey="ke-studio-map-v14-256";
 let cached=null,generated=[];
 try{const raw=JSON.parse(sessionStorage.getItem(cacheKey)||"null");if(Array.isArray(raw)&&raw.length===6){const decoded=raw.map(x=>atob(x));if(decoded.every(x=>x.length===n*n*4))cached=decoded;}}catch(_){}
 status.setAttribute("data-ke-studio-cache",cached?"hit":"generated");
 const faces=[(u,v)=>[1,-v,-u],(u,v)=>[-1,-v,u],(u,v)=>[u,1,v],(u,v)=>[u,-1,-v],(u,v)=>[u,-v,1],(u,v)=>[-u,-v,-1]];
 for(let face=0;face<6;face++){
  const data=new Uint8Array(n*n*4);
  if(cached){const raw=cached[face];for(let i=0;i<data.length;i++)data[i]=raw.charCodeAt(i);}
  else for(let j=0;j<n;j++)for(let i=0;i<n;i++){
   const d=unit(faces[face]((i+.5)*2/n-1,(j+.5)*2/n-1));
   const ambient=.0005+.005*Math.max(d[1],0),c=[ambient*.85,ambient*.9,ambient];let colored=0;
   for(let lampIndex=0;lampIndex<lamps.length;lampIndex++){const L=lamps[lampIndex];
    const front=dot(d,L.d);if(front<=0)continue;
    const x=dot(d,L.right)/L.w,y=dot(d,L.up)/L.h;
    const fall=Math.exp(-1.8*(x*x+y*y))*Math.min(1,front*2);
    if(lampIndex<7){for(let k=0;k<3;k++)c[k]+=L.color[k]*fall;}else colored+=L.color[2]*fall*.93;
   }
   const o=(j*n+i)*4;for(let k=0;k<3;k++)data[o+k]=Math.round(255*Math.sqrt(clamp(c[k]/4,0,1)));data[o+3]=Math.round(255*Math.sqrt(clamp(colored/4,0,1)));
  }
  if(!cached)generated.push(data);
  gl.texImage2D(gl.TEXTURE_CUBE_MAP_POSITIVE_X+face,0,gl.RGBA,n,n,0,gl.RGBA,gl.UNSIGNED_BYTE,data);
 }
 gl.texParameteri(target,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);gl.texParameteri(target,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
 gl.texParameteri(target,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);gl.texParameteri(target,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
 gl.generateMipmap(gl.TEXTURE_CUBE_MAP);gl.uniform1i(uni.studioMap,0);
 // Cache after the first visible frame; gracefully ignore disabled storage or quota limits.
 if(!cached)setTimeout(()=>{try{
  const encoded=generated.map(bytes=>{let raw="";for(let i=0;i<bytes.length;i+=8192)raw+=String.fromCharCode(...bytes.subarray(i,i+8192));return btoa(raw);});
  sessionStorage.setItem(cacheKey,JSON.stringify(encoded));
 }catch(_){}generated=[];},650);
 return tex;
}
const studioTexture=createStudioMap();

function multiply(a,b){const out=new Float32Array(16);for(let c=0;c<4;c++)for(let r=0;r<4;r++)for(let k=0;k<4;k++)out[c*4+r]+=a[k*4+r]*b[c*4+k];return out;}
function perspective(fov,aspect,near,far){const f=1/Math.tan(fov/2),nf=1/(near-far);return new Float32Array([f/aspect,0,0,0,0,f,0,0,0,0,(far+near)*nf,-1,0,0,2*far*near*nf,0]);}
function look(eye,target){const z=unit(sub(eye,target)),x=unit(cross([0,1,0],z)),y=cross(z,x);return new Float32Array([x[0],y[0],z[0],0,x[1],y[1],z[1],0,x[2],y[2],z[2],0,-dot(x,eye),-dot(y,eye),-dot(z,eye),1]);}
gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);
for(const a of Object.values(attr))if(a>=0)gl.enableVertexAttribArray(a);
function mesh(m,backdrop,phase,alloy){
 gl.bindBuffer(gl.ARRAY_BUFFER,m.vb);gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,m.ib);
 if(attr.position>=0)gl.vertexAttribPointer(attr.position,3,gl.FLOAT,false,44,0);
 if(attr.normal>=0)gl.vertexAttribPointer(attr.normal,3,gl.FLOAT,false,44,12);
 if(attr.tangent>=0)gl.vertexAttribPointer(attr.tangent,3,gl.FLOAT,false,44,24);
 if(attr.uv>=0)gl.vertexAttribPointer(attr.uv,2,gl.FLOAT,false,44,36);
 gl.uniform1f(uni.backdrop,backdrop);gl.uniform1f(uni.phase,phase);gl.uniform1f(uni.alloy,alloy);
 gl.drawElements(gl.TRIANGLES,m.count,gl.UNSIGNED_SHORT,0);
}
// Full-resolution scene plus a low-resolution optical scatter pass. Only the
// 3D canvas is composited; live dashboard text and controls are unaffected.
// A dedicated 1024-square light-space depth buffer shared by architecture and hero.
function createHallShadowMap(){
 const size=1024,tex=gl.createTexture(),fb=gl.createFramebuffer(),depth=gl.createRenderbuffer();
 gl.activeTexture(gl.TEXTURE4);gl.bindTexture(gl.TEXTURE_2D,tex);
 gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,size,size,0,gl.RGBA,gl.UNSIGNED_BYTE,null);
 gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.NEAREST);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.NEAREST);
 gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
 gl.bindFramebuffer(gl.FRAMEBUFFER,fb);gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,tex,0);
 gl.bindRenderbuffer(gl.RENDERBUFFER,depth);gl.renderbufferStorage(gl.RENDERBUFFER,gl.DEPTH_COMPONENT16,size,size);gl.framebufferRenderbuffer(gl.FRAMEBUFFER,gl.DEPTH_ATTACHMENT,gl.RENDERBUFFER,depth);
 const complete=gl.checkFramebufferStatus(gl.FRAMEBUFFER)===gl.FRAMEBUFFER_COMPLETE;
 gl.bindFramebuffer(gl.FRAMEBUFFER,null);gl.bindTexture(gl.TEXTURE_2D,null);gl.activeTexture(gl.TEXTURE0);
 gl.uniform1i(uni.hallShadowMap,4);
 if(!complete){gl.deleteTexture(tex);gl.deleteFramebuffer(fb);gl.deleteRenderbuffer(depth);for(let i=0;i<8&&gl.getError()!==gl.NO_ERROR;i++){}return null;}
 const ortho=new Float32Array([1/46,0,0,0,0,1/35,0,0,0,0,-2/110,0,0,0,-1,1]);
 const lightVP=multiply(ortho,look([-24,30,35],[0,-1,-13]));
 function render(){
  gl.activeTexture(gl.TEXTURE4);gl.bindTexture(gl.TEXTURE_2D,null);
  gl.bindFramebuffer(gl.FRAMEBUFFER,fb);gl.viewport(0,0,size,size);gl.clearColor(1,1,1,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
  gl.disable(gl.DITHER);gl.uniform1f(uni.hallShadowPass,1);gl.uniformMatrix4fv(uni.vp,false,lightVP);
  mesh(room.solid,2,0,0);mesh(hero,0,0,0);
  gl.uniform1f(uni.hallShadowPass,0);gl.enable(gl.DITHER);
  gl.bindFramebuffer(gl.FRAMEBUFFER,null);gl.bindTexture(gl.TEXTURE_2D,tex);gl.activeTexture(gl.TEXTURE0);
  gl.uniformMatrix4fv(uni.hallShadowVP,false,lightVP);gl.uniform1f(uni.hallShadowEnabled,1);
 }
 return {render};
}
gl.uniform1i(uni.hallShadowMap,4);
const hallShadows=new URLSearchParams(location.search).get("shadows")==="off"?null:createHallShadowMap();
status.setAttribute("data-ke-shadows",hallShadows?"depth-pcf":"unavailable");
function createAtmospherePass(){
 const vertex=`attribute vec2 quad;varying vec2 st;void main(){st=quad*.5+.5;gl_Position=vec4(quad,0.,1.);}`;
 const scatter=`precision mediump float;varying vec2 st;uniform sampler2D image;uniform vec2 stepUV;
 vec3 sampleLight(vec2 p){vec3 c=texture2D(image,p).rgb;return max(c-vec3(.16),vec3(0.));}
 void main(){vec3 c=sampleLight(st)*.20;
 c+=(sampleLight(st+stepUV*vec2(1.,0.))+sampleLight(st-stepUV*vec2(1.,0.))+sampleLight(st+stepUV*vec2(0.,1.))+sampleLight(st-stepUV*vec2(0.,1.)))*.12;
 c+=(sampleLight(st+stepUV)+sampleLight(st-stepUV)+sampleLight(st+stepUV*vec2(1.,-1.))+sampleLight(st+stepUV*vec2(-1.,1.)))*.08;
 gl_FragColor=vec4(c,1.);}`;
 const reflection=`precision highp float;varying vec2 st;
 uniform sampler2D image;uniform sampler2D depthNormal;uniform vec2 projectionScale;
 float depthAt(vec2 uv){vec2 d=texture2D(depthNormal,uv).ba;return (floor(d.x*255.+.5)*256.+floor(d.y*255.+.5))/1024.;}
 vec3 decodeNormal(vec2 f){f=f*2.-1.;vec3 n=vec3(f,1.-abs(f.x)-abs(f.y));if(n.z<0.)n.xy=(1.-abs(n.yx))*vec2(n.x>=0.?1.:-1.,n.y>=0.?1.:-1.);return normalize(n);}
 vec3 unproject(vec2 uv,float z){return vec3((uv*2.-1.)*projectionScale*z,-z);}
 vec2 project(vec3 p){return .5+.5*p.xy/(max(-p.z,.01)*projectionScale);}
 bool inside(vec2 uv){return uv.x>.005&&uv.y>.005&&uv.x<.995&&uv.y<.995;}
 float occlusionFromDepth(vec2 uv,vec3 P,vec3 N){
  float occ=0.;
  for(int i=0;i<8;i++){
   float a=float(i)*.785398;vec2 q=uv+vec2(cos(a),sin(a))*vec2(.029/projectionScale.x,.029/projectionScale.y);
   if(!inside(q))continue;float d=depthAt(q);if(d<=0.)continue;
   vec3 delta=unproject(q,d)-P;float l=length(delta);
   occ+=max(0.,dot(N,delta/max(l,.001))-.12)*exp(-l*.85);
  }
  return clamp(occ*.22,0.,.48);
 }
 vec3 traceFoldReflection(vec3 P,vec3 N){
  vec3 R=normalize(reflect(normalize(P),N));
  vec3 origin=P+N*.075;float previous=-1.;float previousTravel=0.;bool hasPrevious=false;
  for(int i=0;i<20;i++){
   float k=float(i)+1.;float travel=.14*k+.012*k*k;
   vec3 Q=origin+R*travel;vec2 q=project(Q);
   if(Q.z>=-.1||!inside(q))break;
   float d=depthAt(q);if(d<=0.){hasPrevious=false;continue;}
   float difference=-Q.z-d;
   if(i>1&&hasPrevious&&difference>0.&&previous<=0.&&difference<.45+.018*travel){
    float lo=previousTravel,hi=travel;
    for(int j=0;j<5;j++){float mid=(lo+hi)*.5;vec3 M=origin+R*mid;vec2 uv=project(M);float dz=depthAt(uv);if(dz>0.&&-M.z>dz)hi=mid;else lo=mid;}
    Q=origin+R*hi;q=project(Q);d=depthAt(q);difference=-Q.z-d;
    vec3 hit=unproject(q,d),hitN=decodeNormal(texture2D(depthNormal,q).rg);
    if(d>0.&&difference<.14&&length(hit-P)>.42&&dot(hitN,-R)>.12){
     float edge=smoothstep(.0,.08,min(min(q.x,q.y),min(1.-q.x,1.-q.y)));
     float confidence=edge*(1.-smoothstep(3.,7.5,travel))*(1.-smoothstep(.1,.5,difference));
     vec3 color=texture2D(image,q).rgb;
     return color*color*confidence*.19*smoothstep(.12,.5,dot(hitN,-R));
    }
   }
   previous=difference;previousTravel=travel;hasPrevious=true;
  }
  return vec3(0.);
 }
 void main(){vec4 g=texture2D(depthNormal,st);float d=depthAt(st);if(d<=0.){gl_FragColor=vec4(0.);return;}
 vec3 P=unproject(st,d),N=decodeNormal(g.rg);vec3 bounce=traceFoldReflection(P,N);float occ=occlusionFromDepth(st,P,N);gl_FragColor=vec4(bounce,occ);}`;
 const combine=`precision mediump float;varying vec2 st;uniform sampler2D image;uniform sampler2D glow;uniform sampler2D bounce;uniform sampler2D depthNormal;uniform vec2 stepUV;
 float luma(vec3 c){return dot(c,vec3(.299,.587,.114));}
 void main(){vec3 c=texture2D(image,st).rgb;vec3 g=texture2D(glow,st).rgb;
 // Contrast-adaptive subpixel smoothing of the offscreen silhouette.
 vec3 nw=texture2D(image,st+stepUV*vec2(-1.,1.)).rgb,ne=texture2D(image,st+stepUV).rgb;
 vec3 sw=texture2D(image,st-stepUV).rgb,se=texture2D(image,st+stepUV*vec2(1.,-1.)).rgb;
 float a=luma(nw),b=luma(ne),d=luma(sw),e=luma(se),m=luma(c);
 float lo=min(m,min(min(a,b),min(d,e))),hi=max(m,max(max(a,b),max(d,e)));
 if(hi-lo>max(.035,hi*.13)){
  vec2 dir=vec2(-((a+b)-(d+e)),(a+d)-(b+e));
  float reduce=max((a+b+d+e)*.03125,.0078125);
  dir=clamp(dir/(min(abs(dir.x),abs(dir.y))+reduce),vec2(-5.),vec2(5.))*stepUV;
  vec3 A=.5*(texture2D(image,st-dir/6.).rgb+texture2D(image,st+dir/6.).rgb);
  vec3 B=A*.5+.25*(texture2D(image,st-dir*.5).rgb+texture2D(image,st+dir*.5).rgb);
  float l=luma(B);c=(l<lo||l>hi)?A:B;
 }
 // Reflected visible folds and local concavity shading, without altering UI.
 vec2 depthCode=texture2D(depthNormal,st).ba;
 if(depthCode.x+depthCode.y>0.){vec4 hit=texture2D(bounce,st)*.28;
 for(int j=0;j<4;j++){float a=float(j)*1.570796;vec2 q=st+vec2(cos(a),sin(a))*stepUV*4.;hit+=texture2D(bounce,q)*.18;}
 c=sqrt(max(vec3(0.),c*c*(1.-hit.a*.55)+hit.rgb));}
 // Optical scatter only; preserve the graphite blacks and the crisp metal core.
 c=1.-(1.-c)*(1.-g*.36);gl_FragColor=vec4(clamp(c,0.,1.),1.);}`;
 function link(fragment){const v=compile(gl.VERTEX_SHADER,vertex),f=compile(gl.FRAGMENT_SHADER,fragment);if(!v||!f){if(v)gl.deleteShader(v);if(f)gl.deleteShader(f);return null;}const p=gl.createProgram();gl.attachShader(p,v);gl.attachShader(p,f);gl.linkProgram(p);gl.deleteShader(v);gl.deleteShader(f);if(!gl.getProgramParameter(p,gl.LINK_STATUS)){gl.deleteProgram(p);return null;}return p;}
 const blur=link(scatter),mix=link(combine),reflectPass=link(reflection);if(!blur||!mix||!reflectPass)return null;
 const quad=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,quad);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,3,-1,-1,3]),gl.STATIC_DRAW);
 const bindings=new Map([blur,mix,reflectPass].map(p=>[p,{quad:gl.getAttribLocation(p,"quad"),image:gl.getUniformLocation(p,"image"),step:gl.getUniformLocation(p,"stepUV"),glow:gl.getUniformLocation(p,"glow"),bounce:gl.getUniformLocation(p,"bounce"),depthNormal:gl.getUniformLocation(p,"depthNormal"),projectionScale:gl.getUniformLocation(p,"projectionScale")} ]));
 let scene=null,halo=null,geometry=null,bounce=null;
 function release(t){if(!t)return;gl.deleteTexture(t.tex);gl.deleteFramebuffer(t.fb);if(t.depth)gl.deleteRenderbuffer(t.depth);}
 function target(w,h,depth,nearest=false){
  const tex=gl.createTexture(),fb=gl.createFramebuffer(),rb=depth?gl.createRenderbuffer():null;
  gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,tex);
  gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,w,h,0,gl.RGBA,gl.UNSIGNED_BYTE,null);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,nearest?gl.NEAREST:gl.LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,nearest?gl.NEAREST:gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
  gl.bindFramebuffer(gl.FRAMEBUFFER,fb);gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,tex,0);
  if(rb){gl.bindRenderbuffer(gl.RENDERBUFFER,rb);gl.renderbufferStorage(gl.RENDERBUFFER,gl.DEPTH_COMPONENT16,w,h);gl.framebufferRenderbuffer(gl.FRAMEBUFFER,gl.DEPTH_ATTACHMENT,gl.RENDERBUFFER,rb);}
  const result={tex,fb,depth:rb,w,h};if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE){release(result);return null;}return result;
 }
 function resize(w,h){
  release(scene);release(halo);release(geometry);release(bounce);scene=halo=geometry=bounce=null;
  if(w<=gl.getParameter(gl.MAX_TEXTURE_SIZE)&&h<=gl.getParameter(gl.MAX_TEXTURE_SIZE)&&w<=gl.getParameter(gl.MAX_RENDERBUFFER_SIZE)&&h<=gl.getParameter(gl.MAX_RENDERBUFFER_SIZE)){
   scene=target(w,h,true);if(scene)halo=target(Math.max(1,Math.round(w/4)),Math.max(1,Math.round(h/4)),false);
   if(halo){const rw=Math.max(1,Math.round(w/2)),rh=Math.max(1,Math.round(h/2));geometry=target(rw,rh,true,true);if(geometry)bounce=target(rw,rh,false);}
  }
  gl.bindFramebuffer(gl.FRAMEBUFFER,null);gl.bindTexture(gl.TEXTURE_2D,null);
  if(!scene||!halo||!geometry||!bounce){release(scene);release(halo);release(geometry);release(bounce);scene=halo=geometry=bounce=null;for(let i=0;i<8&&gl.getError()!==gl.NO_ERROR;i++){} }
  status.setAttribute("data-ke-atmosphere",scene?"scatter":"direct");
  status.setAttribute("data-ke-reflections",scene?"screen-space":"environment-only");
 }
 function begin(){gl.bindFramebuffer(gl.FRAMEBUFFER,scene?scene.fb:null);gl.viewport(0,0,canvas.width,canvas.height);gl.useProgram(program);gl.enable(gl.DEPTH_TEST);gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_CUBE_MAP,studioTexture);for(const a of Object.values(attr))if(a>=0)gl.enableVertexAttribArray(a);}
 function pass(p,texture){const l=bindings.get(p);gl.useProgram(p);gl.bindBuffer(gl.ARRAY_BUFFER,quad);gl.enableVertexAttribArray(l.quad);gl.vertexAttribPointer(l.quad,2,gl.FLOAT,false,0,0);gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,texture);gl.uniform1i(l.image,0);}
 function finish(){if(!scene)return;
  // Capture the exact animated mesh's view-space normals and depth.
  gl.bindFramebuffer(gl.FRAMEBUFFER,geometry.fb);gl.viewport(0,0,geometry.w,geometry.h);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
  gl.disable(gl.DITHER);gl.uniform1f(uni.geometryPass,1);mesh(hero,0,0,0);gl.uniform1f(uni.geometryPass,0);gl.enable(gl.DITHER);
  gl.disable(gl.DEPTH_TEST);for(const a of Object.values(attr))if(a>=0)gl.disableVertexAttribArray(a);
  gl.bindFramebuffer(gl.FRAMEBUFFER,bounce.fb);gl.viewport(0,0,bounce.w,bounce.h);pass(reflectPass,scene.tex);
  gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,geometry.tex);gl.uniform1i(bindings.get(reflectPass).depthNormal,1);
  const sy=Math.tan(.83/2);gl.uniform2f(bindings.get(reflectPass).projectionScale,sy*canvas.width/canvas.height,sy);
  gl.drawArrays(gl.TRIANGLES,0,3);gl.disableVertexAttribArray(bindings.get(reflectPass).quad);
  gl.bindFramebuffer(gl.FRAMEBUFFER,halo.fb);gl.viewport(0,0,halo.w,halo.h);pass(blur,scene.tex);gl.uniform2f(bindings.get(blur).step,6/halo.w,6/halo.h);gl.drawArrays(gl.TRIANGLES,0,3);gl.disableVertexAttribArray(bindings.get(blur).quad);
  gl.bindFramebuffer(gl.FRAMEBUFFER,null);gl.viewport(0,0,canvas.width,canvas.height);pass(mix,scene.tex);gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,halo.tex);gl.uniform1i(bindings.get(mix).glow,1);
  gl.activeTexture(gl.TEXTURE2);gl.bindTexture(gl.TEXTURE_2D,bounce.tex);gl.uniform1i(bindings.get(mix).bounce,2);
  gl.activeTexture(gl.TEXTURE3);gl.bindTexture(gl.TEXTURE_2D,geometry.tex);gl.uniform1i(bindings.get(mix).depthNormal,3);
  gl.uniform2f(bindings.get(mix).step,1/canvas.width,1/canvas.height);gl.drawArrays(gl.TRIANGLES,0,3);gl.disableVertexAttribArray(bindings.get(mix).quad);
  for(let i=3;i>=0;i--){gl.activeTexture(gl.TEXTURE0+i);gl.bindTexture(gl.TEXTURE_2D,null);}
 }
 return {resize,begin,finish};
}
const atmosphere=createAtmospherePass();
if(!atmosphere){status.setAttribute("data-ke-atmosphere","direct");status.setAttribute("data-ke-reflections","environment-only");}
const ultra=new URLSearchParams(window.location.search).get("quality")==="ultra";
let frame=0,last=-1e9,lost=false,px=0,py=0,smX=0,smY=0,quality=1,samples=0,total=0,frames=0;
// Damped one-dimensional wave equation (spring tension + velocity diffusion).
// Fixed timestep, bounded forcing, and pinned endpoints; not a 3D CFD solver.
const fluid=new Float32Array(32),velocity=new Float32Array(32),nextVelocity=new Float32Array(32);
let fluidClock=-1,fluidRemainder=0,previousX=0,previousY=0,fluidEnergy=0;
function stepFluid(dt,driveX,driveY){
 const center=15.5+driveX*12.;
 for(let i=1;i<31;i++){
  const d=(i-center)/2.6,force=driveY*Math.exp(-d*d)*3.2;
  const lap=fluid[i-1]+fluid[i+1]-2*fluid[i];
  const visc=velocity[i-1]+velocity[i+1]-2*velocity[i];
  nextVelocity[i]=(velocity[i]+dt*(20*lap-5*fluid[i]+force+2.4*visc))*Math.exp(-3.6*dt);
 }
 fluidEnergy=0;
 for(let i=1;i<31;i++){
  velocity[i]=nextVelocity[i];fluid[i]=clamp(fluid[i]+velocity[i]*dt,-.22,.22);
  fluidEnergy=Math.max(fluidEnergy,Math.abs(fluid[i]));
 }
}
function advanceFluid(now){
 if(fluidClock<0){fluidClock=now;return;}
 const elapsed=clamp((now-fluidClock)*.001,0,.10);fluidClock=now;
 if(reduced.matches){fluid.fill(0);velocity.fill(0);nextVelocity.fill(0);fluidEnergy=0;fluidRemainder=0;return;}
 const dx=smX-previousX,dy=smY-previousY;
 const drive=clamp((dy+.22*dx)/Math.max(elapsed,.016),-1.0,1.0);
 previousX=smX;previousY=smY;fluidRemainder+=elapsed;
 while(fluidRemainder>=1/120){stepFluid(1/120,smX,drive);fluidRemainder-=1/120;}
}
function resize(){
 const w=Math.max(1,innerWidth),h=Math.max(1,innerHeight);
 const pixelRatio=(devicePixelRatio||1)*(ultra?1.5:1);
 const scale=Math.min(pixelRatio,3840/w,2160/h,Math.sqrt(8294400/(w*h)))*quality;
 status.setAttribute("data-ke-quality",ultra?"ultra":"adaptive");
 canvas.width=Math.max(1,Math.round(w*scale));canvas.height=Math.max(1,Math.round(h*scale));
 gl.viewport(0,0,canvas.width,canvas.height);
 if(atmosphere)atmosphere.resize(canvas.width,canvas.height);
}
// Independent architectural camera: floor-level viewpoint with a gentle upward pitch.
// The hero and its depth-normal pass retain the original camera and projection.
function architectureCamera(mx,my,aspect){
 const eye=[mx*.12,-1.45+my*.05,20.5];
 const target=[eye[0],eye[1],0];
 // Shift the lens upward instead of tilting the camera: upright pillars,
 // low horizon and a monumental ceiling in two-point perspective.
 const projection=perspective(.83,aspect,.1,100);projection[9]=.30;
 return {eye,vp:multiply(projection,look(eye,target))};
}
function draw(now){
 frame=0;if(lost||document.hidden)return;
 if(now-last>=15||reduced.matches){
  if(last>=0&&!reduced.matches){total+=Math.min(now-last,500);samples++;}
  if(samples>=60){if(!ultra&&total/samples>42&&quality>.80){quality=Math.max(.80,quality*.92);resize();}samples=0;total=0;}
  const smoothing=1-Math.exp(-Math.min(.10,Math.max(.001,(now-last)*.001))*4.6);
  last=now;
  smX=reduced.matches?0:mix(smX,px,smoothing);smY=reduced.matches?0:mix(smY,py,smoothing);
  advanceFluid(now);
  const time=sceneTime(now);
  const eye=[.15+smX*.42,1.65+smY*.25,16.8];
  const view=look(eye,[0,-.65,0]);
  const vp=multiply(perspective(.83,canvas.width/canvas.height,.1,100),view);
  if(atmosphere)atmosphere.begin();
  gl.clearColor(.025,.035,.055,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
  gl.uniformMatrix4fv(uni.vp,false,vp);gl.uniform3fv(uni.eye,eye);gl.uniform2f(uni.viewport,canvas.width,canvas.height);
  gl.uniform3fv(uni.accentLight,advancePalette(now));gl.uniform1f(uni.mirrorPass,0);
  gl.uniform1f(uni.geometryPass,0);gl.uniformMatrix3fv(uni.viewRotation,false,new Float32Array([view[0],view[1],view[2],view[4],view[5],view[6],view[8],view[9],view[10]]));
  gl.uniform2f(uni.pointer,smX,smY);gl.uniform1f(uni.time,time);
  gl.uniform4f(uni.wake,smX,smY,fluidEnergy,0);
  gl.uniform1fv(uni["fluid[0]"],fluid);
  status.setAttribute("data-ke-fluid",fluidEnergy.toFixed(4));
  status.setAttribute("data-ke-resolution",canvas.width+"x"+canvas.height);
  if(hallShadows){
   hallShadows.render();
   if(atmosphere)atmosphere.begin();else gl.viewport(0,0,canvas.width,canvas.height);
   gl.uniformMatrix4fv(uni.vp,false,vp);
  }
  mesh(bg,1,0,0);
  const roomCamera=architectureCamera(smX,smY,canvas.width/canvas.height);
  gl.uniformMatrix4fv(uni.vp,false,roomCamera.vp);gl.uniform3fv(uni.eye,roomCamera.eye);
  mesh(room.solid,2,0,0);mesh(room.white,2,0,2);mesh(room.accent,2,0,3);
  // Mirror the live metal beneath the floor plane, then composite the stone over it.
  gl.uniform1f(uni.mirrorPass,1);mesh(hero,0,0,0);gl.uniform1f(uni.mirrorPass,0);
  mesh(room.joints,2,0,4);
  gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
  mesh(room.floor,2,0,1);
  // Continuous light coverage sits over the physical gaps, is occluded by walls,
  // and never writes depth across the transparent parts of the plane.
  gl.depthMask(false);mesh(room.floorLightPlane,2,0,7);gl.depthMask(true);
  gl.disable(gl.BLEND);
  // Restore the hero camera before the foreground and subsequent depth-normal pass.
  gl.uniformMatrix4fv(uni.vp,false,vp);gl.uniform3fv(uni.eye,eye);
  // The hero is the foreground layer; retain depth testing within the metal.
  gl.clear(gl.DEPTH_BUFFER_BIT);mesh(hero,0,0,0);
  status.setAttribute("data-ke-architecture","gallery-v25");
  if(atmosphere)atmosphere.finish();
  if(frames===0){
   const error=gl.getError();
   if(error!==gl.NO_ERROR){lost=true;stop();startSoftware3D("WebGL draw error "+error);return;}
   status.setAttribute("data-ke-renderer","webgl-3d");status.removeAttribute("data-ke-renderer-reason");
   console.info("KalshiEdge Liquid Chrome: live WebGL renderer active");
  }
  canvas.classList.add("ke-ready");recordMotion(time,++frames);
 }
 if(!reduced.matches)frame=scheduleFrame(draw);
}
function start(){if(!lost&&!document.hidden&&!frame){last=-1e9;fluidClock=-1;previousX=smX;previousY=smY;fluidRemainder=0;frame=scheduleFrame(draw);}}
function stop(){if(frame)cancelScheduledFrame(frame);frame=0;}
window.addEventListener("pointermove",e=>{
 if(reduced.matches)return;
 const x=clamp(e.clientX/Math.max(1,innerWidth)*2-1,-1,1),y=clamp(1-e.clientY/Math.max(1,innerHeight)*2,-1,1);
 px=x;py=y;
},{passive:true});
function centerPointer(){px=0;py=0;}
document.documentElement.addEventListener("pointerleave",centerPointer,{passive:true});
window.addEventListener("blur",centerPointer);
window.addEventListener("resize",()=>{if(!lost){resize();start();}},{passive:true});
document.addEventListener("visibilitychange",()=>{if(document.hidden){stop();centerPointer();}else start();});
if(reduced.addEventListener)reduced.addEventListener("change",()=>{stop();start();});
canvas.addEventListener("webglcontextlost",e=>{e.preventDefault();if(lost)return;lost=true;stop();startSoftware3D("WebGL context lost");});
window.addEventListener("pagehide",stop);window.addEventListener("pageshow",start);
watchForecast(start);resize();if(previousScene&&!document.hidden)draw(performance.now());else start();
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
    return page.replace("</body>", wrap_scene(ARCTIC_SCRIPT) + "</body>", 1)
