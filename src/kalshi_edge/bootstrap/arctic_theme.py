"""Self-contained interactive WebGL mesh scene for the local dashboard.

The rendering layer is decorative and has no network, storage, credentials,
trading callbacks, or external assets. All geometry and GLSL are original.
"""
from __future__ import annotations

import re
from .site_motion import MOTION_SCRIPT

ARCTIC_STYLE = r"""
/* SIGNAL FIELD — neutral optical glass, open scene, precise data typography. */
html{color-scheme:dark;scrollbar-color:#a3a8b0 #353b44}
html body{
 --bg:#6c747f;--panel:#222830;--panel2:#303741;--line:#ffffff40;
 --text:#fafbfe;--fg:#fafbfe;--muted:#d5d9df;--cyan:#dfeaff;
 --accent:#edf3ff;--edge:#ffffff55;--border:#ffffff55;
 --mint:#76efc5;--pink:#ff8d9e;--amber:#f8cf91;--radius:6px;
 margin:0;min-height:100vh;position:relative;isolation:isolate;
 background:#8b929e!important;color:var(--text);
 font-family:"Segoe UI",system-ui,sans-serif;
}
html body::before,html body::after{content:none!important;background:none!important;animation:none!important;filter:none!important;transform:none!important}
.ke-arctic-world{position:fixed;inset:0;z-index:-1;pointer-events:none;overflow:hidden;
 background:radial-gradient(ellipse at 72% 15%,#d7dce4,transparent 55%),linear-gradient(160deg,#a4acb7,#777f8c 58%,#414a57)}
#ke-ice-canvas{position:absolute;inset:0;width:100%;height:100%;display:block;opacity:0;transition:opacity .4s}
#ke-ice-canvas.ke-ready{opacity:1}
.ke-arctic-world::after{content:"";position:absolute;inset:0;pointer-events:none;
 background:linear-gradient(90deg,#161d2b38,transparent 26%,transparent 74%,#161d2b38),
 linear-gradient(180deg,#19202b42,transparent 22%,transparent 76%,#11172348)}
.ke-ice-frame{position:fixed;inset:20px;pointer-events:none;z-index:0;
 background:linear-gradient(#fff9,#fff9) left top/20px 1px no-repeat,
 linear-gradient(#fff9,#fff9) left top/1px 20px no-repeat,
 linear-gradient(#fff9,#fff9) right top/20px 1px no-repeat,
 linear-gradient(#fff9,#fff9) right top/1px 20px no-repeat,
 linear-gradient(#fff9,#fff9) left bottom/20px 1px no-repeat,
 linear-gradient(#fff9,#fff9) left bottom/1px 20px no-repeat,
 linear-gradient(#fff9,#fff9) right bottom/20px 1px no-repeat,
 linear-gradient(#fff9,#fff9) right bottom/1px 20px no-repeat}
.ke-scene-caption{display:none;position:fixed;z-index:0;bottom:35px;left:50%;transform:translateX(-50%);
 text-align:center;pointer-events:none;color:#fff;text-shadow:0 1px 8px #202733;
 font:11px/1.7 "Cascadia Mono",Consolas,monospace;letter-spacing:.13em}
.ke-scene-caption strong{display:block;font-size:13px;font-weight:600;letter-spacing:.22em}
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
 animation:none!important;border:1px solid #e7ecf34d!important;border-radius:6px!important;
 background:linear-gradient(150deg,#20262fd9,#141b25e8)!important;
 box-shadow:0 10px 38px #161c2930,inset 0 1px #ffffff17!important;
 backdrop-filter:none!important;-webkit-backdrop-filter:none!important
}
html body :is(.site-nav,.market-picker summary){background:#252b35c9!important;box-shadow:none!important;border-radius:3px!important}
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
/* Open the center of the desktop composition, rather than cover the scene with
   two full-height rectangles. Retain all existing control and scroll regions. */
@media(min-width:1440px){
 html body[data-page="trade"] .shell{max-width:none;width:100%;padding:0 38px 30px}
 html body[data-page="trade"] .site-header{padding:20px 0 24px}
 html body[data-page="trade"] .layout{
  grid-template-columns:minmax(380px,460px) minmax(0,1fr) minmax(380px,460px);
  gap:24px;grid-template-rows:minmax(0,1fr);align-items:start;flex:1;min-height:0
 }
 html body[data-page="trade"] .layout>.forecast{grid-column:1;align-self:start;height:auto;max-height:100%;
  padding:20px 20px 18px;overflow-y:auto;scrollbar-width:thin}
 html body[data-page="trade"] .layout>.context{grid-column:3;align-self:start;height:auto;max-height:100%;overflow:auto}
 html body[data-page="trade"] .layout>.context>.manual-trade{height:auto;min-height:0;max-height:none;overflow:visible}
 html body[data-page="trade"] .forecast .hero-price-number{font-size:clamp(21px,6.3cqw,32px)}
 html body[data-page="trade"] .forecast .hero-price-grid{padding:13px 10px}
 html body[data-page="trade"] .forecast .hero-price-half+.hero-price-half{padding-left:10px;margin-left:7px}
 html body[data-page="trade"] .forecast .hero-clock-panel{padding:10px 9px}
 html body[data-page="trade"] .forecast .hero-clock-label{font-size:9px}
 html body[data-page="trade"] .forecast .hero-clock-number{font-size:29px}
 html body[data-page="trade"] .forecast .hero-lock-time{font-size:15px}
 html body[data-page="trade"] .forecast .direction{font-size:56px}
 html body[data-page="trade"] .forecast .lock-banner{border-radius:4px;background:#141d24e0}
 html body[data-page="trade"] .forecast .hero-clock-panel{background:#161b23d9;border-color:#9ca4ad52}
 html body[data-page="trade"] .manual-trade .mt-tab{color:#aeb7c5;letter-spacing:1px}
 html body[data-page="trade"] .manual-trade .mt-tab.active{color:#fff}
 html body[data-page="trade"] .manual-trade .mt-top{padding:0 12px}
 html body[data-page="trade"] .manual-trade .mt-main{padding:16px}
 html body[data-page="trade"] .manual-trade .mt-title{font-size:18px}
 html body[data-page="trade"] .manual-trade .mt-row{font-size:13px;color:#d1d7e0}
 html body[data-page="trade"] .manual-trade .mt-fine{color:#bec7d3}
 html body[data-page="trade"] .manual-trade .mt-sub{color:#c9d0db}
 html body[data-page="trade"] .manual-trade .mt-action:disabled{opacity:.55}
 html body[data-page="trade"] .ke-scene-caption{display:block}
}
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
<div class="ke-scene-caption" aria-hidden="true"><strong>SIGNAL FIELD // 01</strong>DRAG EMPTY SPACE TO ORBIT &nbsp; / &nbsp; DOUBLE CLICK TO RESET</div>
"""

ARCTIC_SCRIPT = r"""<script>
(function(){
"use strict";
const canvas=document.getElementById("ke-ice-canvas");
if(!canvas)return;
let gl;
try{gl=canvas.getContext("webgl",{alpha:false,antialias:true,depth:true,stencil:false,powerPreference:"low-power",preserveDrawingBuffer:false});}catch(_){return;}
if(!gl)return;
const VS=`
attribute vec3 position;
attribute vec3 normal;
attribute float shade;
uniform float material;
varying float visibility;
uniform mat4 vp;
uniform vec3 offset;
uniform vec2 rotation;
uniform float tilt;
varying vec3 world;
varying vec3 norm;
vec3 spin(vec3 p){
 vec2 yz=mat2(cos(tilt),sin(tilt),-sin(tilt),cos(tilt))*p.yz;
 vec2 xz=mat2(rotation.x,rotation.y,-rotation.y,rotation.x)*vec2(p.x,yz.y);
 return vec3(xz.x,yz.x,xz.y);
}
void main(){
 visibility=shade;
 if(material>3.5){world=position;norm=normal;gl_Position=vec4(position.xy,.9999,1.);return;}
 world=spin(position)+offset;norm=spin(normal);
 gl_Position=vp*vec4(world,1.);
}
`;
const FS=`
precision highp float;
uniform vec3 eye;
uniform float material;
varying vec3 world;
varying vec3 norm;
varying float visibility;
float hash(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453123);}
float noise(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);
 return mix(mix(hash(i),hash(i+vec2(1.,0.)),f.x),mix(hash(i+vec2(0.,1.)),hash(i+vec2(1.,1.)),f.x),f.y);}
float fbm(vec2 p){
 mat2 m=mat2(.8,.6,-.6,.8);
 float f=.50*noise(p);p=m*p*2.03;f+=.25*noise(p);
 p=m*p*2.07;f+=.125*noise(p);p=m*p*2.09;f+=.0625*noise(p);
 return f;
}
vec3 sky(vec3 d){
 float v=clamp(d.y*.85+.38,0.,1.);
 return mix(vec3(.49,.53,.60),vec3(.78,.81,.86),v);
}
void main(){
 if(material>3.5){
  vec2 p=world.xy;float cloud=fbm(p*vec2(1.3,3.5)+vec2(5.,1.));
  vec3 haze=mix(vec3(.61,.64,.69),vec3(.76,.79,.84),smoothstep(-.6,1.,p.y));
  haze+=.032*(cloud-.4);gl_FragColor=vec4(haze,1.);return;
 }
 vec3 n=normalize(norm);vec3 view=normalize(eye-world);
 vec3 light=normalize(vec3(-.57,.54,-.45));
 float dist=length(eye-world);
 vec3 col;
 if(material<.5){
  vec2 p=world.xz;
  float base=fbm(p*.53), fine=fbm(p*4.8), grain=noise(p*28.);
  float dx=fbm((p+vec2(.025,0.))*4.8)-fine;
  float dz=fbm((p+vec2(0.,.025))*4.8)-fine;
  n=normalize(n+vec3(-dx*3.3,0.,-dz*3.3));
  float slope=1.-clamp(n.y,0.,1.);
  float snow=smoothstep(.17,.68,n.y*.62+base*.38-.24);
  vec3 rock=mix(vec3(.048,.058,.073),vec3(.22,.25,.30),base);
  vec3 frost=mix(vec3(.20,.24,.30),vec3(.56,.60,.66),fine);
  vec3 albedo=mix(rock,frost,snow);
  albedo*=.75+.34*grain+.21*sin(world.y*8.+base*12.)*slope;
  float diff=max(dot(n,light),0.);
  float ambient=.16+.25*max(n.y,0.);
  vec2 shadowP=(p-vec2(1.0,5.8))*vec2(.67,1.0);
  float contact=1.-.52*exp(-dot(shadowP,shadowP)*.24);
  float occlusion=.78+.22*base;
  float sheen=pow(max(dot(reflect(-light,n),view),0.),20.)*.12*snow;
  col=albedo*(ambient+.95*diff*visibility)*contact*occlusion+sheen*.55;
 }else{
  vec2 p=world.xz+world.y*vec2(.73,1.1);
  float detail=fbm(p*7.),grain=noise(p*65.);
  float bump=noise(p*14.);
  vec3 micro=vec3(noise((p+vec2(.024,0.))*14.)-bump,noise((p+vec2(.018,.013))*14.)-bump,noise((p+vec2(0.,.024))*14.)-bump);
  n=normalize(n+(micro-n*dot(n,micro))*.20);
  vec3 h=normalize(light+view);
  float diff=max(dot(n,light),0.);
  float spec=pow(max(dot(n,h),0.),28.);
  float fresnel=pow(1.-max(dot(n,view),0.),4.);
  vec3 reflection=sky(reflect(-view,n));
  if(material>2.5){
   col=vec3(.13,.16,.21)*(.42+diff*1.2)+reflection*(.17+.6*fresnel)+vec3(.85,.95,1.)*spec*.65;
   col+=vec3(.38,.43,.52)*pow(abs(n.z),4.);
  }else if(material>1.5){
   col=vec3(.93,.96,1.)*(1.1+.3*fresnel);
  }else{
   float tone=.045+detail*.12+grain*.035;
   col=vec3(tone*.91,tone*.97,tone*1.09)*(.42+1.10*diff);
   col+=reflection*(.035+.36*fresnel)+vec3(.95,.98,1.)*spec*.75;
   float coreLight=pow(max(dot(n,normalize(vec3(0.,4.,5.)-world)),0.),3.);
   col+=vec3(.50,.60,.76)*coreLight*.46;
  }
 }
 float fogDist=max(0.,dist-12.);
 float fog=1.-exp(-fogDist*.014-fogDist*fogDist*.00028);
 col=mix(col,vec3(.48,.51,.57),fog);
 col=pow(clamp(col,0.,1.6),vec3(.4545));
 col+=vec3((hash(gl_FragCoord.xy)-.5)*.014);
 gl_FragColor=vec4(clamp(col,0.,1.),1.);
}
`;
function compile(kind,src){
 const sh=gl.createShader(kind);gl.shaderSource(sh,src);gl.compileShader(sh);
 if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS)){console.warn("Signal Field shader:",gl.getShaderInfoLog(sh));gl.deleteShader(sh);return null;}
 return sh;
}
const vs=compile(gl.VERTEX_SHADER,VS),fs=compile(gl.FRAGMENT_SHADER,FS);
if(!vs||!fs){if(vs)gl.deleteShader(vs);if(fs)gl.deleteShader(fs);return;}
const program=gl.createProgram();gl.attachShader(program,vs);gl.attachShader(program,fs);gl.linkProgram(program);
gl.deleteShader(vs);gl.deleteShader(fs);
if(!gl.getProgramParameter(program,gl.LINK_STATUS)){gl.deleteProgram(program);return;}
gl.useProgram(program);
const loc={p:gl.getAttribLocation(program,"position"),n:gl.getAttribLocation(program,"normal"),s:gl.getAttribLocation(program,"shade"),
 vp:gl.getUniformLocation(program,"vp"),eye:gl.getUniformLocation(program,"eye"),
 offset:gl.getUniformLocation(program,"offset"),rotation:gl.getUniformLocation(program,"rotation"),
 tilt:gl.getUniformLocation(program,"tilt"),material:gl.getUniformLocation(program,"material")};
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
const mix=(a,b,t)=>a+(b-a)*t;
const smooth=(a,b,x)=>{const t=clamp((x-a)/(b-a),0,1);return t*t*(3-2*t);};
const sub=(a,b)=>a.map((x,i)=>x-b[i]);
const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const unit=a=>{const d=Math.hypot(...a)||1;return a.map(x=>x/d);};
const dot=(a,b)=>a.reduce((s,x,i)=>s+x*b[i],0);
function hash(x,z){
 let n=Math.imul(x|0,374761393)+Math.imul(z|0,668265263)|0;
 n=Math.imul(n^(n>>>13),1274126177);return ((n^(n>>>16))>>>0)/4294967295;
}
function noise(x,z){
 const X=Math.floor(x),Z=Math.floor(z),u=smooth(0,1,x-X),v=smooth(0,1,z-Z);
 return mix(mix(hash(X,Z),hash(X+1,Z),u),mix(hash(X,Z+1),hash(X+1,Z+1),u),v);
}
function fbm(x,z,n=5){
 let s=0,w=.5;
 for(let i=0;i<n;i++){s+=noise(x,z)*w;const a=x*.83-z*.56,b=x*.56+z*.83;x=a*2.03+13;z=b*2.03-7;w*=.5;}
 return s;
}
function height(x,z){
 const wx=x+(fbm(x*.08,z*.08)-.5)*7;
 const wz=z+(fbm(x*.09+23,z*.09)-.5)*7;
 const far=smooth(10,42,z);
 const peaks=[[ -22,39,8.8,17],[5,55,12.5,21],[30,40,8.3,15],[-36,13,5.8,12],[31,8,5.2,10]];
 let mountain=0;
 for(const [px,pz,h,w] of peaks){const d=((wx-px)**2+(wz-pz)**2)/(w*w);mountain+=h*Math.exp(-d);}
 mountain*=.79+.43*fbm(wx*.10,wz*.10,4);
 let hills=(fbm(wx*.16,wz*.16,5)-.36)*6.2+mountain+far*.7;
 let ridges=1-Math.abs(2*noise(wx*.24,wz*.24)-1);
 hills+=ridges*ridges*(.55+far*1.15)+(fbm(x*.88,z*.88,3)-.5)*.90;
 const center=smooth(2.8,7.4,Math.hypot(x*.8,z-5));
 return mix(.30+.12*fbm(x*.8,z*.8,3),hills,center);
}
function upload(vertices,indices){
 const vb=gl.createBuffer(),ib=gl.createBuffer();
 gl.bindBuffer(gl.ARRAY_BUFFER,vb);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(vertices),gl.STATIC_DRAW);
 gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ib);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,new Uint16Array(indices),gl.STATIC_DRAW);
 return {vb,ib,count:indices.length};
}
function terrainMesh(){
 const vertices=[],indices=[],n=236;
 const xmin=-52,xmax=52,zmin=-32,zmax=78,stepX=(xmax-xmin)/n,stepZ=(zmax-zmin)/n;
 for(let j=0;j<=n;j++)for(let i=0;i<=n;i++){
  const x=xmin+i*stepX,z=zmin+j*stepZ,y=height(x,z);
  const normal=unit([height(x-.11,z)-height(x+.11,z),.22,height(x,z-.11)-height(x,z+.11)]);
  let occ=0;
  for(const d of [1.2,2.8,5.5,10,18])occ=Math.max(occ,height(x-d*.78,z-d*.62)-y-d*.68);
  const shade=1-.78*smooth(.06,.85,occ);
  vertices.push(x,y,z,...normal,shade);
 }
 for(let j=0;j<n;j++)for(let i=0;i<n;i++){
  const a=j*(n+1)+i,b=a+n+1;
  indices.push(a,b,a+1,a+1,b,b+1);
 }
 return upload(vertices,indices);
}
function face(v,i,pts,expected){
 let normal=unit(cross(sub(pts[1],pts[0]),sub(pts[2],pts[0])));
 if(dot(normal,expected)<0)normal=normal.map(x=>-x);
 const a=v.length/7;
 for(const p of pts)v.push(...p,...normal,1);
 for(let k=1;k+1<pts.length;k++)i.push(a,a+k,a+k+1);
}
/* Chamfered, solid annular blocks. Rounded-profile bevels produce real edge
   highlights and cast the silhouette of a segmented precision sculpture. */
function sculptureMesh(radius,width,depth,angle){
 const v=[],ind=[],w=width/2,d=depth/2,b=Math.min(w,d)*.30;
 const profile=[[-w+b,-d],[w-b,-d],[w,-d+b],[w,d-b],[w-b,d],[-w+b,d],[-w,d-b],[-w,-d+b]];
 const steps=12;
 function point(a,k){const p=profile[k];return [(radius+p[0])*Math.cos(a),(radius+p[0])*Math.sin(a),p[1]];}
 for(let j=0;j<steps;j++){
  const a=-angle/2+angle*j/steps,c=-angle/2+angle*(j+1)/steps,m=(a+c)/2;
  for(let k=0;k<8;k++){
   const next=(k+1)%8,p=profile[k],q=profile[next],rad=(p[0]+q[0])/2,dep=(p[1]+q[1])/2;
   face(v,ind,[point(a,k),point(c,k),point(c,next),point(a,next)],[Math.cos(m)*rad,Math.sin(m)*rad,dep]);
  }
 }
 for(const a of [-angle/2,angle/2]){
  const pts=profile.map((_,k)=>point(a,k));
  const sign=a<0?-1:1;
  face(v,ind,pts,[-Math.sin(a)*sign,Math.cos(a)*sign,0]);
 }
 return upload(v,ind);
}
function coreMesh(){
 const v=[],ind=[];
 function bar(x,y,length,width,depth,angle){
  const w=width/2,d=depth/2,b=.075,half=length/2;
  const profile=[[-w+b,-d],[w-b,-d],[w,-d+b],[w,d-b],[w-b,d],[-w+b,d],[-w,d-b],[-w,-d+b]];
  const ca=Math.cos(angle),sa=Math.sin(angle);
  const transform=(p)=>[p[0]*ca-p[1]*sa+x,p[0]*sa+p[1]*ca+y,p[2]];
  const orient=(p)=>[p[0]*ca-p[1]*sa,p[0]*sa+p[1]*ca,p[2]];
  const ys=[-half,-half+b,half-b,half];
  function pt(layer,k){const p=profile[k],scale=layer===0||layer===3?.72:1;return transform([p[0]*scale,ys[layer],p[1]*scale]);}
  for(let j=0;j<3;j++)for(let k=0;k<8;k++){
   const l=(k+1)%8,p=profile[k],q=profile[l];
   face(v,ind,[pt(j,k),pt(j+1,k),pt(j+1,l),pt(j,l)],orient([p[0]+q[0],j===0?-.15:j===2?.15:0,p[1]+q[1]]));
  }
  for(const layer of [0,3])face(v,ind,profile.map((_,k)=>pt(layer,k)),orient([0,layer===0?-1:1,0]));
 }
 // Camera looks toward +Z, so the sculpture's front reads correctly.
 bar(.43,0,2.02,.34,.43,0);
 bar(-.16,.52,1.39,.34,.43,.76);
 bar(-.16,-.52,1.39,.34,.43,-.76);
 return upload(v,ind);
}
const skyMesh=upload([-1,-1,0,0,0,1,1,3,-1,0,0,0,1,1,-1,3,0,0,0,1,1],[0,1,2]);
const terrain=terrainMesh(),outer=sculptureMesh(2.55,.72,1.04,Math.PI*2/12-.052),
 inner=sculptureMesh(1.45,.10,.18,Math.PI*2/4-.035),
 core=coreMesh();
function multiply(a,b){
 const out=new Float32Array(16);
 for(let c=0;c<4;c++)for(let r=0;r<4;r++)for(let k=0;k<4;k++)out[c*4+r]+=a[k*4+r]*b[c*4+k];
 return out;
}
function perspective(fov,aspect,near,far){
 const f=1/Math.tan(fov/2),nf=1/(near-far);
 return new Float32Array([f/aspect,0,0,0,0,f,0,0,0,0,(far+near)*nf,-1,0,0,2*far*near*nf,0]);
}
function look(eye,target){
 const z=unit(sub(eye,target)),x=unit(cross([0,1,0],z)),y=cross(z,x);
 return new Float32Array([x[0],y[0],z[0],0,x[1],y[1],z[1],0,x[2],y[2],z[2],0,-dot(x,eye),-dot(y,eye),-dot(z,eye),1]);
}
/* Rotation in the ring plane is an attribute-space transform, so the segment
   vertices stay static on the GPU. World-space yaw is applied in the shader. */
function segmentMesh(meshAngle,r,w,d,arc){
 const v=[],ind=[],half=w/2,deep=d/2,b=Math.min(half,deep)*.30;
 const profile=[[-half+b,-deep],[half-b,-deep],[half,-deep+b],[half,deep-b],[half-b,deep],[-half+b,deep],[-half,deep-b],[-half,-deep+b]];
 const steps=12,point=(a,k)=>[(r+profile[k][0])*Math.cos(a),(r+profile[k][0])*Math.sin(a),profile[k][1]];
 for(let j=0;j<steps;j++){
  const a=meshAngle-arc/2+arc*j/steps,c=meshAngle-arc/2+arc*(j+1)/steps,m=(a+c)/2;
  for(let k=0;k<8;k++){const l=(k+1)%8,p=profile[k],q=profile[l],rr=(p[0]+q[0])/2,zz=(p[1]+q[1])/2;
   face(v,ind,[point(a,k),point(c,k),point(c,l),point(a,l)],[Math.cos(m)*rr,Math.sin(m)*rr,zz]);}
 }
 for(const sign of [-1,1]){const a=meshAngle+sign*arc/2;face(v,ind,profile.map((_,k)=>point(a,k)),[-Math.sin(a)*sign,Math.cos(a)*sign,0]);}
 return upload(v,ind);
}
const outerBlocks=[outer],innerBlocks=[inner];
for(let k=1;k<12;k++)outerBlocks.push(segmentMesh(k*Math.PI/6,2.55,.72,1.04,Math.PI/6-.052));
for(let k=1;k<4;k++)innerBlocks.push(segmentMesh(k*Math.PI/2,1.45,.10,.18,Math.PI/2-.035));
gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);
gl.enableVertexAttribArray(loc.p);gl.enableVertexAttribArray(loc.n);gl.enableVertexAttribArray(loc.s);
function renderMesh(mesh,offset,yaw,tilt,mat){
 gl.bindBuffer(gl.ARRAY_BUFFER,mesh.vb);
 gl.vertexAttribPointer(loc.p,3,gl.FLOAT,false,28,0);gl.vertexAttribPointer(loc.n,3,gl.FLOAT,false,28,12);
 gl.vertexAttribPointer(loc.s,1,gl.FLOAT,false,28,24);
 gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,mesh.ib);
 gl.uniform3fv(loc.offset,offset);gl.uniform2f(loc.rotation,Math.cos(yaw),Math.sin(yaw));
 gl.uniform1f(loc.tilt,tilt);gl.uniform1f(loc.material,mat);
 gl.drawElements(gl.TRIANGLES,mesh.count,gl.UNSIGNED_SHORT,0);
}
const reduced=window.matchMedia("(prefers-reduced-motion: reduce)");
let frame=0,last=-1e9,lost=false,drag=null,orbit=0,pitch=0,px=0,py=0,smX=0,smY=0;
let quality=1,slow=0,samples=0,dtSum=0;
function resize(){
 const w=Math.max(1,innerWidth),h=Math.max(1,innerHeight);
 const scale=Math.min(devicePixelRatio||1,1920/w,1080/h)*quality;
 canvas.width=Math.max(1,Math.round(w*scale));canvas.height=Math.max(1,Math.round(h*scale));
 gl.viewport(0,0,canvas.width,canvas.height);
}
function draw(now){
 frame=0;if(lost||document.hidden)return;
 if(now-last>=32||reduced.matches){
  const dt=last<0?33:now-last;last=now;
  if(!reduced.matches&&samples<100){dtSum+=Math.min(dt,500);samples++;
   if(samples%24===0&&dtSum/samples>55&&quality>.65){quality=Math.max(.65,quality*.83);resize();dtSum=0;samples=0;slow++;}}
  smX=mix(smX,px,.10);smY=mix(smY,py,.10);
  const t=reduced.matches?0:now*.001;
  const yaw=orbit+(reduced.matches?0:smX*.045+Math.sin(t*.11)*.014);
  const eye=[Math.sin(yaw)*15,5.2+pitch+(reduced.matches?0:smY*.35),5-Math.cos(yaw)*15];
  const vp=multiply(perspective(.79,canvas.width/canvas.height,.12,150),look(eye,[0,3.0,5]));
  gl.clearColor(.77,.80,.85,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
  gl.uniformMatrix4fv(loc.vp,false,vp);gl.uniform3fv(loc.eye,eye);
  renderMesh(skyMesh,[0,0,0],0,0,4);
  renderMesh(terrain,[0,0,0],0,0,0);
  const centerY=4.0+Math.sin(t*.65)*.16,spin=.63+Math.sin(t*.23)*.20;
  for(let k=0;k<outerBlocks.length;k++){
   const a=k*Math.PI/6,flare=.10+.16*Math.sin(t*.80+k*.75)+.38*Math.max(0,Math.sin(a));
   const dx=Math.cos(a)*flare,dY=Math.sin(a)*flare,dz=Math.sin(t*.43+k*.51)*.27;
   renderMesh(outerBlocks[k],[dx,centerY+dY,5+dz],spin,.10,1);
  }
  for(let k=0;k<innerBlocks.length;k++)renderMesh(innerBlocks[k],[0,centerY,5],-spin-.3,-.32,2);
  renderMesh(core,[0,centerY,5],spin+.12*Math.sin(t*.27),.12,3);
  canvas.classList.add("ke-ready");
 }
 if(!reduced.matches)frame=requestAnimationFrame(draw);
}
function start(){if(!lost&&!document.hidden&&!frame){last=-1e9;frame=requestAnimationFrame(draw);}}
function stop(){if(frame)cancelAnimationFrame(frame);frame=0;}
function isSceneTarget(e){
 const el=e.target;
 return el instanceof Element&&(el===document.body||el.matches(".shell,.layout,main"));
}
window.addEventListener("pointermove",e=>{
 px=e.clientX/Math.max(1,innerWidth)*2-1;py=1-e.clientY/Math.max(1,innerHeight)*2;
 if(drag&&drag.id===e.pointerId){orbit=clamp(drag.orbit+(e.clientX-drag.x)*.004,-.65,.65);
 pitch=clamp(drag.pitch+(e.clientY-drag.y)*.012,-1.2,2.0);start();}
},{passive:true});
window.addEventListener("pointerdown",e=>{if(e.button===0&&isSceneTarget(e)){drag={id:e.pointerId,x:e.clientX,y:e.clientY,orbit,pitch};}},{passive:true});
function endDrag(e){if(drag&&drag.id===e.pointerId)drag=null;}
window.addEventListener("pointerup",endDrag,{passive:true});
window.addEventListener("pointercancel",endDrag,{passive:true});
window.addEventListener("blur",()=>{drag=null;});
window.addEventListener("dblclick",e=>{if(isSceneTarget(e)){orbit=0;pitch=0;start();}},{passive:true});
window.addEventListener("resize",()=>{if(!lost){resize();start();}},{passive:true});
document.addEventListener("visibilitychange",()=>{if(document.hidden)stop();else start();});
if(reduced.addEventListener)reduced.addEventListener("change",()=>{stop();start();});
canvas.addEventListener("webglcontextlost",e=>{e.preventDefault();lost=true;stop();canvas.classList.remove("ke-ready");});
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
