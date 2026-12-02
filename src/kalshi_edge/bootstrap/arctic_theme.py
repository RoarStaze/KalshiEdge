"""Liquid Chrome: self-contained passive WebGL backdrop for the local dashboard.

The rendering layer is decorative and has no network, storage, credentials,
trading callbacks, or external assets. All geometry and GLSL are original.
"""
from __future__ import annotations

import re
from .site_motion import MOTION_SCRIPT

ARCTIC_STYLE = r"""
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
@media(prefers-reduced-motion: reduce){
 #ke-ice-canvas{transition:none}
 html body :is(.card,.wx-panel,.gp-panel,.site-nav,.ke-neon-target){animation:none!important}
}
"""

ARCTIC_WORLD = r"""
<div class="ke-arctic-world" aria-hidden="true">
 <canvas id="ke-ice-canvas" aria-hidden="true" tabindex="-1"></canvas>
</div>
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
   last=now;const t=reduced.matches?0:now*.001;
   mx=reduced.matches?0:mx+(targetX-mx)*.10;my=reduced.matches?0:my+(targetY-my)*.10;
   const w=surface.width,h=surface.height;
   const bg=ctx.createRadialGradient(w*(.18+mx*.08),h*(.30-my*.07),0,w*.5,h*.5,w*.85);
   bg.addColorStop(0,"#101c2e");bg.addColorStop(.46,"#080e18");bg.addColorStop(1,"#05080d");ctx.fillStyle=bg;ctx.fillRect(0,0,w,h);
   const faces=[],steps=124,sides=44,rings=[];
   function point(u,a){
    const f=u*Math.PI*2,x=(u-.5)*30,ca=Math.cos(a),sa=Math.sin(a);
    const fold=Math.sin(ca*4.7+1.25*Math.sin(f*1.3-t*.95)+.24*Math.sin(f*3.1-t*1.1)+.8*ca*Math.sin(f*1.8-t*.35));
    const detail=Math.sin(ca*15+1.8*Math.sin(f*1.25-t*.38));
    const width=2.25+.32*Math.sin(f*1.3+t*.45)+.27*Math.cos(f*2-t*.58);
    const twist=.82*Math.sin(f*1.27-.45-t*.29)+.32*Math.cos(f*2.15+t*.32);
    const y=width*ca,d=(.94+.26*fold+.035*detail)*sa;
    const local=Math.exp(-Math.pow(x*.075-mx*.68,2)*2.8);
    const center=-.45-1.95*Math.sin(f*1.06-.52)+.38*Math.sin(f*2.1+1.5)+.48*Math.sin((f-t*.85)*1.45+1.2)+.20*Math.sin(f*3-t*.91)+my*.12*local;
    const z=1.10*Math.cos(f*1.07+.3)+.52*Math.sin((f-t*.85)*1.7)+mx*.09*local+.19*local*Math.sin(f*2.4-t*1.1);
    return [x,center+y*Math.cos(twist)-d*Math.sin(twist),z+y*Math.sin(twist)+d*Math.cos(twist)+.15*sa*Math.sin(f*2.5-t*1.15+ca*2.7)];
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
    const spec=Math.pow(Math.max(0,reflect[0]*-.42+reflect[1]*.58+reflect[2]*.69),12);
    const rim=Math.pow(1-Math.abs(n[2]),2);
    const fold=Math.sin(Math.cos(a)*4.7+1.25*Math.sin(f*1.3-t*.95)+.24*Math.sin(f*3.1-t*1.1)+.8*Math.cos(a)*Math.sin(f*1.8-t*.35));
    const e=Math.pow(.5-.5*fold,5)*(.12+.88*Math.pow(.5+.5*Math.sin(u*22-t*2.9+Math.cos(a)*2.5+.8*Math.sin(u*12-t*.82)),5));
    const v=clamp(9+24*rim+218*spec,0,245);
    faces.push({p,z:p.reduce((s,x)=>s+x[2],0)/4,c:"rgb("+Math.round(clamp(v+e*3,0,255))+","+Math.round(clamp(v+e*64,0,255))+","+Math.round(clamp(v+e*180,0,255))+")"});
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
 resize();start();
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
vec3 liquidDeform(vec2 st){
 float u=st.x,a=st.y*6.28318530718;
 float x=(u-.5)*30.;
 float f=x*.28;
 float adv=f-time*.43;
 float ca=cos(a),sa=sin(a);
 float center=1.66*sin(f-.18)+.28*sin(f*1.8+1.5)+.048*x;
 center+=.21*sin(adv*1.8)+.09*sin(f*3.-time*.64);
 float z=.70*cos(f+.35)+.20*sin(adv*1.5);
 float twist=.78*sin(f*.85-.35)+.38*cos(f*1.53+.28)+.11*sin(adv*1.3);
 float width=2.48+.34*cos(f*1.15+.7)+.15*sin(adv*1.2);
 // Continuously rounded, corrugated cross section: three irregular broad
 // ridges separated by valleys. Their spacing drifts along the ribbon.
 float phase=ca*7.6+.80*sin(f*.95-time*.30)+1.25*ca*sin(f*.62+.6)+.45*ca*ca*sin(adv*.9);
 float ridge=.5+.5*cos(phase);
 float ridge2=.5+.5*cos(phase*2.+.54);
 float depth=(.31+.68*pow(ridge,1.25)+.08*ridge2)*sa;
 depth+=.25*ca*sin(f*1.7+.4)+.19*sin(a*3.+f*.9-time*.25);
 float y=width*ca+.17*sin(a*2.+f*1.2)+.09*sin(phase)*sa;
 // Fold the whole cross section in 3D, rather than draw stripes on it.
 float c=cos(twist),ss=sin(twist);
 vec2 p=vec2(y*c-depth*ss,y*ss+depth*c);
 float fluidY=viscousHeight(x);
 float local=exp(-((x*.09-pointer.x*.85)*(x*.09-pointer.x*.85))*4.);
 center+=fluidY*.7+pointer.y*.12*local;
 z+=fluidY*.38+pointer.x*.09*local;
 p.y+=.085*sa*sin(f*2.2-time*.54+ca*2.3);
 return vec3(x+.42*ca*sin(f*.72+.4),center+p.x,z+p.y);
}
void main(){
 tex=uv;
 if(backdrop>.5){world=position;norm=normal;along=tangent;gl_Position=vec4(position.xy,.99999,1.);return;}
 vec3 p=liquidDeform(uv);
 vec3 dt=liquidDeform(uv+vec2(.00035,0.))-liquidDeform(uv-vec2(.00035,0.));
 vec3 da=liquidDeform(uv+vec2(0.,.00035))-liquidDeform(uv-vec2(0.,.00035));
 world=p; norm=normalize(cross(da,dt)); along=normalize(dt);
 gl_Position=vp*vec4(world,1.);
}
`;
const FS=`
precision highp float;
uniform vec3 eye;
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
float softbox(vec3 r,vec3 d,float w,float h){
 vec3 right=normalize(cross(vec3(0.,1.,0.),d));vec3 up=cross(d,right);
 float facing=max(dot(r,d),0.);
 vec2 q=vec2(dot(r,right)/w,dot(r,up)/h)/max(facing,.035);
 q=clamp(q,vec2(-20.),vec2(20.));
 return exp(-dot(q,q))*smoothstep(.02,.38,facing);
}
vec3 studio(vec3 r){
 vec3 col=vec3(.00030,.00040,.00060);
 vec3 key=normalize(vec3(-.44,.77,.68));
 // White strip light, soft reflection envelope, and a separate neutral fill.
 col+=vec3(1.04,1.12,1.24)*softbox(r,key,1.05,.145);
 col+=vec3(.20,.23,.29)*softbox(r,key,.88,.34);
 col+=vec3(.56,.59,.64)*softbox(r,normalize(vec3(.50,-.48,.83)),.98,.17);
 col+=vec3(.055,.069,.087)*softbox(r,normalize(vec3(.50,-.48,.83)),1.30,.37);
 col+=vec3(.38,.42,.48)*softbox(r,normalize(vec3(-.82,-.15,-.49)),.18,.56);
 col+=vec3(.22,.25,.31)*softbox(r,normalize(vec3(.56,.45,-.60)),.34,.11);
 col+=vec3(.002,.041,.125)*softbox(r,normalize(vec3(.82,.18,.48)),.32,.65);
 col+=vec3(.002,.008,.015)*max(r.y,0.);
 return col;
}
vec3 film(vec3 c){c=max(c,vec3(0.));return clamp((c*(2.51*c+.03))/(c*(2.43*c+.59)+.14),0.,1.);}
float channelPhase(vec2 st){
 float x=(st.x-.5)*30.,a=st.y*6.28318530718;
 float f=x*.28,adv=f-time*.43,ca=cos(a);
 return ca*7.6+.80*sin(f*.95-time*.30)+1.25*ca*sin(f*.62+.6)+.45*ca*ca*sin(adv*.9);
}
vec3 energyEmission(vec2 st,float fres){
 float x=(st.x-.5)*30.,a=st.y*6.28318530718,ca=cos(a);
 float f=x*.28,phase=channelPhase(st);
 float valley=.5-.5*cos(phase);
 float channel=pow(valley,5.0);
 float wave=.5+.5*sin(f*3.1-time*1.8+ca*2.1+.45*sin(f*2.-time*.65));
 float fine=.5+.5*sin(f*5.8-time*3.1+ca*3.5);
 float current=.12+.61*wave*wave+.27*fine*fine;
 float local=exp(-((x*.09-pointer.x*.85)*(x*.09-pointer.x*.85))*4.);
 float wakeGlow=clamp(wake.z,0.,.35)*local;
 // Dark troughs retain black chrome; only traveling current illuminates them.
 return vec3(.0003,.014,.042)*pow(valley,2.6)*current+vec3(.0004,.068,.20)*channel*(current+wakeGlow*.20)*(.85+.15*fres);
}
void main(){
 if(backdrop>.5){
  vec2 p=world.xy;vec2 q=(p-vec2(-.22,.28)-pointer*.08)*vec2(.95,1.1);
  vec3 c=vec3(.006,.009,.015)+vec3(.013,.025,.048)*exp(-dot(q,q)*2.8);
  gl_FragColor=vec4(c,1.);return;
 }
 vec3 n=normalize(norm),t=normalize(along),v=normalize(eye-world);
 if(dot(n,v)<0.)n=-n;
 vec3 bitangent=normalize(cross(n,t));
 vec3 r=reflect(-v,n);
 float fres=pow(1.-max(dot(n,v),0.),5.);
 // Small directional blur, not broad painted-on white bands.
 vec3 env=studio(r)*.70;
 env+=studio(normalize(r+bitangent*.026))*.15;
 env+=studio(normalize(r-bitangent*.026))*.15;
 float crease=.5+.5*cos(channelPhase(tex));
 float occlusion=.45+.55*smoothstep(.08,.88,crease);
 vec3 conductor=mix(vec3(.83,.86,.91),vec3(1.),fres);
 vec3 c=vec3(.00025,.00033,.00050)+env*conductor*occlusion;
 vec3 lamp=normalize(vec3(pointer.x*.65,pointer.y*.43,1.));
 float highlight=pow(max(dot(r,lamp),0.),48.);
 c+=vec3(.006,.044,.14)*highlight*.30;
 c+=energyEmission(tex,fres);
 c=pow(film(c),vec3(.4545));
 c+=(hash(gl_FragCoord.xy)-.5)*.0015;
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
const uni=Object.fromEntries(["vp","backdrop","time","pointer","phase","eye","alloy","wake","fluid[0]"].map(n=>[n,gl.getUniformLocation(program,n)]));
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
 const v=[],ind=[],rows=464,sides=136;
 for(let i=0;i<=rows;i++){
  const u=-.52+i/rows*2.04;
  for(let j=0;j<=sides;j++)v.push(0,0,0,0,0,1,1,0,0,u,j/sides);
 }
 for(let i=0;i<rows;i++)for(let j=0;j<sides;j++){
  const a=i*(sides+1)+j,b=a+sides+1;ind.push(a,b,a+1,a+1,b,b+1);
 }
 return upload(v,ind);
}
const bg=upload([-1,-1,0,0,0,1,1,0,0,0,0, 3,-1,0,0,0,1,1,0,0,1,0, -1,3,0,0,0,1,1,0,0,0,1],[0,1,2]);
const hero=ribbonMesh();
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
  const time=reduced.matches?0:now*.001;
  const eye=[smX*.38,smY*.24,14.5];
  const vp=multiply(perspective(.83,canvas.width/canvas.height,.1,100),look(eye,[0,0,0]));
  gl.clearColor(.025,.035,.055,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
  gl.uniformMatrix4fv(uni.vp,false,vp);gl.uniform3fv(uni.eye,eye);
  gl.uniform2f(uni.pointer,smX,smY);gl.uniform1f(uni.time,time);
  gl.uniform4f(uni.wake,smX,smY,fluidEnergy,0);
  gl.uniform1fv(uni["fluid[0]"],fluid);
  status.setAttribute("data-ke-fluid",fluidEnergy.toFixed(4));
  status.setAttribute("data-ke-resolution",canvas.width+"x"+canvas.height);
  mesh(bg,1,0,0);
  mesh(hero,0,0,0);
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
