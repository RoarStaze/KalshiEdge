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
 background:radial-gradient(ellipse at 14% 48%,#263649,transparent 48%),radial-gradient(ellipse at 86% 30%,#30394a,transparent 48%),#090e17}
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
function startSoftware3D(reason){
 const surface=document.createElement("canvas");
 surface.id="ke-ice-canvas";surface.setAttribute("aria-hidden","true");surface.tabIndex=-1;
 const ctx=surface.getContext("2d",{alpha:false});
 if(!ctx){document.documentElement.setAttribute("data-ke-renderer","unavailable");console.error("KalshiEdge 3D: no rendering context",reason);return;}
 canvas.replaceWith(surface);
 const status=document.documentElement;
 status.setAttribute("data-ke-renderer","software-3d");status.setAttribute("data-ke-renderer-reason",reason);
 console.warn("KalshiEdge: using live software 3D renderer",reason);
 const reduced=window.matchMedia("(prefers-reduced-motion: reduce)");
 const clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
 let targetX=0,targetY=0,mx=0,my=0,raf=0,last=-1e9,frames=0;
 function resize(){const w=Math.max(1,innerWidth),h=Math.max(1,innerHeight),s=Math.min(1,1440/w,900/h);surface.width=Math.round(w*s);surface.height=Math.round(h*s);}
 function project3D(p,w,h){const depth=18-p[2];const f=h*1.28/depth;return [w*.5+(p[0]-mx*.95)*f,h*.5-(p[1]-my*.65)*f,p[2]];}
 function render(now){
  raf=0;if(document.hidden)return;
  if(now-last>=32||reduced.matches){
   last=now;const t=reduced.matches?0:now*.001;
   mx=reduced.matches?0:mx+(targetX-mx)*.10;my=reduced.matches?0:my+(targetY-my)*.10;
   const w=surface.width,h=surface.height;
   const bg=ctx.createRadialGradient(w*(.18+mx*.08),h*(.30-my*.07),0,w*.5,h*.5,w*.85);
   bg.addColorStop(0,"#162b45");bg.addColorStop(.46,"#0b1528");bg.addColorStop(1,"#050910");ctx.fillStyle=bg;ctx.fillRect(0,0,w,h);
   const faces=[],steps=92,sides=8;
   for(let k=0;k<6;k++){
    const rings=[],width=[1.65,1.02,1.28,.80,1.70,.94][k],thick=.32;
    for(let i=0;i<=steps;i++){
     const u=-.18+i/steps*1.36,x=(u-.5)*34;
     const y=1.8*Math.sin(u*5.8+k*.46+t*.36)+.8*Math.sin(u*10.2+k*.35-t*.27)+(k-2.5)*1.02+.24*x+my*.36;
     const z=2.3*Math.cos(u*4.8+k*.52+t*.25)+(k-2.5)*.77+mx*.52;
     const twist=.9*Math.sin(u*5.8+k*.65+t*.38)+.42*Math.cos(u*10+k*.2);
     const ring=[];
     for(let j=0;j<sides;j++){
      const a=j*Math.PI*2/sides,co=Math.cos(a),si=Math.sin(a);
      const b=Math.sign(co)*Math.pow(Math.abs(co),.5)*width,c=Math.sign(si)*Math.pow(Math.abs(si),.5)*thick;
      ring.push(project3D([x,y+b*Math.cos(twist)-c*Math.sin(twist),z+b*Math.sin(twist)+c*Math.cos(twist)],w,h));
     }rings.push(ring);
    }
    for(let i=0;i<steps;i++)for(let j=0;j<sides;j++){
     const l=(j+1)%sides,p=[rings[i][j],rings[i+1][j],rings[i+1][l],rings[i][l]];
     const u=-.18+(i+.5)/steps*1.36;
     const a=(j+.5)*Math.PI*2/sides,twist=.9*Math.sin(u*5.8+k*.65+t*.38)+.42*Math.cos(u*10+k*.2);
     const angle=a+twist+mx*.5,shine=Math.pow(Math.max(0,Math.cos(angle-.45-my*.55)),5);
     const rim=Math.pow(Math.abs(Math.sin(angle)),6);
     const glow=.5+.5*Math.sin(i/steps*8-t*.55+k*.7);
     const v=clamp(11+28*rim+146*shine+9*glow,0,190);
     const vein=Math.exp(-Math.pow(Math.sin(a*2+u*17+2.1*Math.sin(u*13-t*.76+k)+.83*Math.sin(u*31+t*.92)),2)*9);
     const pulse=Math.pow(.5+.5*Math.sin(u*24-t*2.4+k),4);
     const e=vein*(.24+.76*pulse);
     faces.push({p,z:p.reduce((s,x)=>s+x[2],0)/4,c:"rgb("+Math.round(clamp(v*.83+e*7,0,255))+","+Math.round(clamp(v*.94+e*66,0,255))+","+Math.round(clamp(v*1.10+e*190,0,255))+")"});
    }
   }
   faces.sort((a,b)=>a.z-b.z);
   for(const face of faces){const p=face.p;ctx.beginPath();ctx.moveTo(p[0][0],p[0][1]);for(let i=1;i<4;i++)ctx.lineTo(p[i][0],p[i][1]);ctx.closePath();ctx.fillStyle=face.c;ctx.fill();ctx.strokeStyle=face.c;ctx.lineWidth=.6;ctx.stroke();}
   surface.classList.add("ke-ready");status.setAttribute("data-ke-frame",String(++frames));
  }
  if(!reduced.matches)raf=requestAnimationFrame(render);
 }
 function start(){if(!raf&&!document.hidden){last=-1e9;raf=requestAnimationFrame(render);}}
 function stop(){if(raf)cancelAnimationFrame(raf);raf=0;}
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
try{gl=canvas.getContext("webgl",{alpha:false,depth:true,antialias:true,stencil:false,powerPreference:"low-power",preserveDrawingBuffer:false});}catch(_){startSoftware3D("WebGL context creation threw");return;}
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
uniform float phase;
varying vec3 world;
varying vec3 norm;
varying vec3 along;
varying vec2 tex;
vec3 liquidDeform(vec3 p){
 float x=p.x;
 float a=.69*x-time*.85+phase*.88;
 float b=.34*x+time*.48-phase*.53;
 float c=.94*x-time*1.32+phase*1.17;
 float ripple=.14*sin(c+p.y*.42);
 float swell=1.+.11*sin(b)+.045*sin(c);
 p.y=p.y*swell+.65*sin(a)+.38*sin(b+p.z*.35)+ripple;
 p.z=p.z+.78*cos(a*.73+phase)+.33*sin(c)+.22*p.y*sin(b);
 float d=length(vec2(x*.073,p.y*.13)-pointer*.55);
 float influence=exp(-d*d*2.0);
 p.y+=pointer.y*.48*influence;
 p.z+=.82*influence*sin(x*.49-time*.80+pointer.x*1.7);
 return p;
}
void main(){
 tex=uv;
 if(backdrop>.5){world=position;norm=normal;along=tangent;gl_Position=vec4(position.xy,.99999,1.);return;}
 float a=.10*sin(time*.38+phase)+pointer.x*.16;
 float b=.07*cos(time*.31+phase)+pointer.y*.13;
 mat3 R=mat3(cos(a),0.,-sin(a),0.,1.,0.,sin(a),0.,cos(a));
 mat3 S=mat3(1.,0.,0.,0.,cos(b),sin(b),0.,-sin(b),cos(b));
 vec3 t=normalize(tangent);
 vec3 k=normalize(cross(normal,t));
 vec3 p=liquidDeform(position);
 vec3 dt=liquidDeform(position+t*.018)-liquidDeform(position-t*.018);
 vec3 dk=liquidDeform(position+k*.018)-liquidDeform(position-k*.018);
 world=R*S*p;
 norm=normalize(R*S*cross(dt,dk));
 along=normalize(R*S*dt);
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
uniform float alloy;
varying vec3 world;
varying vec3 norm;
varying vec3 along;
varying vec2 tex;
float hash(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
float noise(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(hash(i),hash(i+vec2(1.,0.)),f.x),mix(hash(i+vec2(0.,1.)),hash(i+vec2(1.,1.)),f.x),f.y);}
float boxLight(vec3 r,vec3 d,float width,float height){
 vec3 right=normalize(cross(vec3(0.,1.,0.),d));
 vec3 up=cross(d,right);
 float front=max(dot(r,d),0.);
 float x=clamp(dot(r,right)/max(front,.01),-16.,16.),y=clamp(dot(r,up)/max(front,.01),-16.,16.);
 return exp(-pow(abs(x)/width,4.)-pow(abs(y)/height,4.))*smoothstep(.02,.5,front);
}
vec3 studio(vec3 r){
 vec3 e=vec3(.009,.014,.026);
 e+=vec3(.68,.76,.90)*boxLight(r,normalize(vec3(-.75,.68,1.)),.37,.91);
 e+=vec3(.92,.98,1.)*boxLight(r,normalize(vec3(.30,.9,.3)),1.5,.13);
 e+=vec3(.035,.20,.69)*boxLight(r,normalize(vec3(.95,-.20,.55)),.17,1.3);
 e+=vec3(.095,.16,.29)*boxLight(r,normalize(vec3(-.9,-.25,-.12)),.18,.65);
 e+=vec3(.035,.05,.08)*max(r.y,0.);
 return e;
}
vec3 film(vec3 c){c=max(c,vec3(0.));return clamp((c*(2.51*c+.03))/(c*(2.43*c+.59)+.14),0.,1.);}
vec3 energyEmission(vec2 st,float fres){
 float u=st.x;
 float v=st.y*6.2831853;
 float wave=sin(v*2.+u*17.+2.1*sin(u*13.-time*.76+phase)+.83*sin(u*31.+time*.92));
 float fil=abs(wave);
 float vein=exp(-fil*fil*115.);
 float halo=exp(-fil*fil*9.);
 float travel=.5+.5*sin(u*24.-time*2.4+phase*2.0+sin(v*2.+u*8.));
 float pulse=pow(travel,4.);
 float stream=.25+.75*pulse;
 float swell=.5+.5*sin(u*9.-time*.65+phase);
 float cursorD=(u-.5-pointer.x*.33)*4.;
 float cursor=exp(-cursorD*cursorD); 
 float strength=(.38+.62*swell)*(.7+.30*cursor);
 return (vec3(.003,.10,.76)*halo*(.13+.27*stream)+vec3(.009,.29,1.35)*vein*stream*.82+vec3(.10,.66,1.9)*vein*pulse*.47)*strength*(.68+.32*fres);
}
void main(){
 if(backdrop>.5){
  vec2 p=world.xy;
  vec2 l=(p-vec2(-.77,.25)-pointer*.12)*vec2(.85,1.0);
  vec2 r=(p-vec2(.84,-.26)-pointer*.08)*vec2(.9,1.0);
  vec3 c=vec3(.005,.008,.016)+vec3(.013,.028,.065)*exp(-dot(l,l)*2.6)+vec3(.016,.024,.047)*exp(-dot(r,r)*3.);
  c+=vec3(.004,.011,.023)*exp(-abs(p.y+.28*p.x)*7.);
  float grain=(hash(gl_FragCoord.xy)-.5)*.009;
  gl_FragColor=vec4(clamp(pow(clamp(c,0.,1.),vec3(.68))+grain,0.,1.),1.);return;
 }
 vec3 n=normalize(norm),t=normalize(along),v=normalize(eye-world);
 vec3 bitangent=normalize(cross(n,t));
 float ripple=sin(tex.x*54.+sin(tex.y*18.)*1.8-time*1.25+phase);
 n=normalize(n+bitangent*ripple*.015);
 vec3 refl=reflect(-v,n);
 float fres=pow(1.-max(dot(n,v),0.),4.);
 vec3 env=studio(refl);
 vec3 envSoft=studio(normalize(refl+bitangent*.09))+studio(normalize(refl-bitangent*.09));
 env=mix(env,envSoft*.5,.15);
 vec3 base=mix(vec3(.018,.025,.042),vec3(.085,.095,.12),alloy);
 vec3 color=base*(.22+.25*max(n.y,0.))+env*(.70+.62*fres);
 vec3 lamp=vec3(pointer.x*8.,pointer.y*5.,7.);
 vec3 delta=lamp-world;
 vec3 light=normalize(delta);
 float spec=pow(max(dot(n,normalize(light+v)),0.),36.);
 color+=vec3(.08,.28,.78)*spec*.54/(1.+.025*dot(delta,delta));
 vec3 energy=energyEmission(tex,fres);
 color+=energy;
 float farFade=exp(-max(0.,length(eye-world)-10.)*.014);
 color=mix(vec3(.008,.015,.032),color,farFade);
 color=pow(film(color),vec3(.4545));
 color+=(hash(gl_FragCoord.xy)-.5)*.009;
 gl_FragColor=vec4(clamp(color,0.,1.),1.);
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
const uni=Object.fromEntries(["vp","backdrop","time","pointer","phase","eye","alloy"].map(n=>[n,gl.getUniformLocation(program,n)]));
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
/* Each ribbon is a solid, rounded rectangular cross-section swept along
   a smooth spatial curve. Normals follow the twisted surface, not a flat quad. */
function ribbonMesh(index){
 const v=[],ind=[],rows=260,sides=32;
 const width=[1.65,1.02,1.28,.80,1.70,.94][index];
 const thick=[.39,.23,.34,.18,.39,.25][index];
 const center=u=>{
  const x=(u-.5)*27;
  const y=1.85*Math.sin(u*5.5+index*.46)+1.02*Math.sin(u*10.2+index*.38)+(index-2.5)*1.05+.25*x;
  const z=2.10*Math.cos(u*4.8+index*.52)+(index-2.5)*.70;
  return [x,y,z];
 };
 function sample(u,a){
  const c=center(u),t=unit(sub(center(u+.0007),center(u-.0007)));
  const up=unit(cross([0,0,1],t)),side=unit(cross(t,up));
  const twist=.85*Math.sin(u*5.8+index*.7)+.48*Math.cos(u*10.+index*.20);
  const n=add(mul(up,Math.cos(twist)),mul(side,Math.sin(twist)));
  const b=unit(cross(t,n));
  const co=Math.cos(a),si=Math.sin(a);
  const exp=.62;
  const w=width*(.78+.22*Math.sin(u*Math.PI));
  const x=Math.sign(co)*Math.pow(Math.abs(co),exp)*w;
  const y=Math.sign(si)*Math.pow(Math.abs(si),exp)*thick;
  return add(c,add(mul(n,x),mul(b,y)));
 }
 for(let i=0;i<=rows;i++){
  const u=-.32+i/rows*1.64;
  for(let j=0;j<=sides;j++){
   const a=j/sides*2*Math.PI,p=sample(u,a);
   const t=unit(sub(sample(u+.0005,a),sample(u-.0005,a)));
   const across=unit(sub(sample(u,a+.001),sample(u,a-.001)));
   let n=unit(cross(across,t));
   if(dot(n,sub(p,center(u)))<0)n=mul(n,-1);
   v.push(...p,...n,...t,u,j/sides);
  }
 }
 for(let i=0;i<rows;i++)for(let j=0;j<sides;j++){
  const a=i*(sides+1)+j,b=a+sides+1;ind.push(a,b,a+1,a+1,b,b+1);
 }
 return upload(v,ind);
}
const bg=upload([-1,-1,0,0,0,1,1,0,0,0,0, 3,-1,0,0,0,1,1,0,0,1,0, -1,3,0,0,0,1,1,0,0,0,1],[0,1,2]);
const ribbons=Array.from({length:6},(_,i)=>ribbonMesh(i));
function multiply(a,b){const out=new Float32Array(16);for(let c=0;c<4;c++)for(let r=0;r<4;r++)for(let k=0;k<4;k++)out[c*4+r]+=a[k*4+r]*b[c*4+k];return out;}
function perspective(fov,aspect,near,far){const f=1/Math.tan(fov/2),nf=1/(near-far);return new Float32Array([f/aspect,0,0,0,0,f,0,0,0,0,(far+near)*nf,-1,0,0,2*far*near*nf,0]);}
function look(eye,target){const z=unit(sub(eye,target)),x=unit(cross([0,1,0],z)),y=cross(z,x);return new Float32Array([x[0],y[0],z[0],0,x[1],y[1],z[1],0,x[2],y[2],z[2],0,-dot(x,eye),-dot(y,eye),-dot(z,eye),1]);}
gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);
for(const a of Object.values(attr))gl.enableVertexAttribArray(a);
function mesh(m,backdrop,phase,alloy){
 gl.bindBuffer(gl.ARRAY_BUFFER,m.vb);gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,m.ib);
 gl.vertexAttribPointer(attr.position,3,gl.FLOAT,false,44,0);
 gl.vertexAttribPointer(attr.normal,3,gl.FLOAT,false,44,12);
 gl.vertexAttribPointer(attr.tangent,3,gl.FLOAT,false,44,24);
 gl.vertexAttribPointer(attr.uv,2,gl.FLOAT,false,44,36);
 gl.uniform1f(uni.backdrop,backdrop);gl.uniform1f(uni.phase,phase);gl.uniform1f(uni.alloy,alloy);
 gl.drawElements(gl.TRIANGLES,m.count,gl.UNSIGNED_SHORT,0);
}
const reduced=window.matchMedia("(prefers-reduced-motion: reduce)");
let frame=0,last=-1e9,lost=false,px=0,py=0,smX=0,smY=0,quality=1,samples=0,total=0,frames=0;
function resize(){
 const w=Math.max(1,innerWidth),h=Math.max(1,innerHeight);
 const scale=Math.min(devicePixelRatio||1,1920/w,1080/h)*quality;
 canvas.width=Math.max(1,Math.round(w*scale));canvas.height=Math.max(1,Math.round(h*scale));
 gl.viewport(0,0,canvas.width,canvas.height);
}
function draw(now){
 frame=0;if(lost||document.hidden)return;
 if(now-last>=32||reduced.matches){
  if(last>=0&&!reduced.matches){total+=Math.min(now-last,500);samples++;}
  if(samples>=40){if(total/samples>53&&quality>.60){quality=Math.max(.60,quality*.82);resize();}samples=0;total=0;}
  last=now;
  smX=reduced.matches?0:mix(smX,px,.075);smY=reduced.matches?0:mix(smY,py,.075);
  const time=reduced.matches?0:now*.001;
  const eye=[smX*1.25,smY*.85,14.5];
  const vp=multiply(perspective(.83,canvas.width/canvas.height,.1,100),look(eye,[0,0,0]));
  gl.clearColor(.025,.035,.055,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
  gl.uniformMatrix4fv(uni.vp,false,vp);gl.uniform3fv(uni.eye,eye);
  gl.uniform2f(uni.pointer,smX,smY);gl.uniform1f(uni.time,time);
  mesh(bg,1,0,0);
  for(let i=0;i<ribbons.length;i++)mesh(ribbons[i],0,i*.91,i===1||i===4?.65:.12);
  if(frames===0){
   const error=gl.getError();
   if(error!==gl.NO_ERROR){lost=true;stop();startSoftware3D("WebGL draw error "+error);return;}
   status.setAttribute("data-ke-renderer","webgl-3d");status.removeAttribute("data-ke-renderer-reason");
   console.info("KalshiEdge Liquid Chrome: live WebGL renderer active");
  }
  canvas.classList.add("ke-ready");status.setAttribute("data-ke-frame",String(++frames));
 }
 if(!reduced.matches)frame=requestAnimationFrame(draw);
}
function start(){if(!lost&&!document.hidden&&!frame){last=-1e9;frame=requestAnimationFrame(draw);}}
function stop(){if(frame)cancelAnimationFrame(frame);frame=0;}
window.addEventListener("pointermove",e=>{if(!reduced.matches){px=clamp(e.clientX/Math.max(1,innerWidth)*2-1,-1,1);py=clamp(1-e.clientY/Math.max(1,innerHeight)*2,-1,1);}},{passive:true});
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
