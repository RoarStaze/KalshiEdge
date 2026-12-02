// Real-time physically based environment. No trading state or network access.
const TAU=2*Math.PI, clamp=(x,a,b)=>Math.max(a,Math.min(b,x)), bell=x=>Math.exp(-x*x);
const smooth=x=>{x=clamp(x,0,1);return x*x*(3-2*x);};
export function loft(x,k,t){
 const center=1.05*bell((x+12)/4.8)-1.60*bell((x+5.1)/4.7)+1.75*bell((x-4.7)/5.5)+.68*smooth(x/12)+.23*Math.sin(x*.46-t*.58)+.12*Math.sin(x*.78-t*.87);
 const width=2.35+.48*bell((x+5)/5)+.38*bell((x-9)/5)+.18*Math.sin(x*.21+.9);
 const curl=.78*Math.sin(x*.20+.35)+.31*Math.sin(x*.36-.4)+.07*Math.sin(x*.32-t*.51);
 const r1=-.56+.20*Math.sin(x*.42-.6)+.10*Math.sin(x*.66-t*.32),r2=.06+.21*Math.sin(x*.32+1.8),r3=.58+.12*Math.sin(x*.55+.3);
 const A=bell((k-r1)/(.25+.06*bell(x*.17))),B=bell((k-r2)/(.29+.06*Math.sin(x*.23+1))),C=bell((k-r3)/(.22+.07*bell((x-5)*.20)));
 const depth=(1.05+.64*bell((x+6)*.19))*A-(.70+.78*bell((x-1)*.20))*B+(.48+1.10*bell((x-5)*.20))*C+.55*k*Math.sin(x*.32+.9)+.22*Math.sin(x*.58-k*3.2-t*.60);
 const y=width*k+.36*k*k*Math.sin(x*.29-.7),z=2.55*Math.sin(x*.18-.7)+.32*Math.sin(x*.44-t*.42)-.095*x;
 return [x+.75*k*Math.sin(x*.31+.7)+.26*k*k*Math.sin(x*.5),center+y*Math.cos(curl)-depth*Math.sin(curl),z+y*Math.sin(curl)+depth*Math.cos(curl)];
}
const sub=(a,b)=>a.map((v,i)=>v-b[i]),dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0),cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
export function shellPoint(x,a,t){
 const k=Math.cos(a),p=loft(x,k,t),lo=loft(x,k-.008,t),hi=loft(x,k+.008,t);
 const section=sub(hi,lo),longitudinal=sub(loft(x+.012,k,t),loft(x-.012,k,t));
 const normal=cross(longitudinal,section),len=Math.max(Math.hypot(...normal),1e-9),n=normal.map(v=>v/len);
 const second=hi.map((v,i)=>v+lo[i]-2*p[i]),radius=.7*dot(section,section)/Math.max(4*Math.abs(dot(second,n)),1e-9);
 const wanted=.065+.012*(1-k*k),thickness=wanted*radius/(wanted+radius),offset=Math.sin(a)*thickness;
 return p.map((v,i)=>v+n[i]*offset);
}
export function makeRibbon(T,rows=144,sides=56){
 // Keep every original ring, adding only hidden continuation at both ends.
 const pad=Math.ceil(8*rows/36),total=rows+2*pad;
 const stride=sides+1,count=(total+1)*stride,positions=new Float32Array(count*3),uvs=new Float32Array(count*2),indices=[];
 for(let i=0;i<=total;i++)for(let j=0;j<=sides;j++){
  const n=i*stride+j;uvs[n*2]=(i-pad)/rows;uvs[n*2+1]=j/sides;
  if(i<total&&j<sides)indices.push(n,n+1,n+stride,n+1,n+stride+1,n+stride);
 }
 const geometry=new T.BufferGeometry(),position=new T.BufferAttribute(positions,3);position.setUsage(T.DynamicDrawUsage);
 geometry.setAttribute("position",position);geometry.setAttribute("uv",new T.BufferAttribute(uvs,2));geometry.setIndex(indices);
 function update(t){
  for(let i=0;i<=total;i++)for(let j=0;j<=sides;j++){
   const x=-18+36*(i-pad)/rows,angle=(j===sides?0:j)*TAU/sides;
   const end=clamp(x,-18,18),delta=x-end,d=Math.abs(delta);
   let p=shellPoint(x,angle,t);
   if(d>0){
    const anchor=shellPoint(end,angle,t),weight=smooth(d/1.5);
    p=p.map((v,k)=>v*(1-weight)+(anchor[k]+(k===0?delta:0))*weight);
    p[2]+=.40*d*smooth(d/2);
   }
   const n=(i*stride+j)*3;
   positions[n]=p[0]*1.55;positions[n+1]=p[1]-.16;positions[n+2]=p[2];
  }
  position.needsUpdate=true;geometry.computeVertexNormals();
  // Both copies of the UV seam occupy the same point and share a smooth normal.
  const normals=geometry.attributes.normal.array;
  for(let i=0;i<=total;i++){
   const a=i*stride*3,b=(i*stride+sides)*3;
   const x=normals[a]+normals[b],y=normals[a+1]+normals[b+1],z=normals[a+2]+normals[b+2],d=Math.max(1e-9,Math.hypot(x,y,z));
   normals[a]=normals[b]=x/d;normals[a+1]=normals[b+1]=y/d;normals[a+2]=normals[b+2]=z/d;
  }
  geometry.attributes.normal.needsUpdate=true;geometry.computeBoundingSphere();
 }
 update(0);return {geometry,update};
}
export function startScene(T,Reflector,canvas,onFailure){
 const status=document.documentElement,q=new URLSearchParams(location.search),ultra=q.get("quality")==="ultra";
 const mq=matchMedia("(prefers-reduced-motion: reduce)"),reduced=()=>q.get("motion")==="off"||(q.get("motion")==="auto"&&mq.matches);
 const renderer=new T.WebGLRenderer({canvas,antialias:true,alpha:false,powerPreference:"high-performance"});
 let raf=0,stopped=false,failed=false,frames=0,px=0,py=0,mx=0,my=0,last=performance.now(),lastEnv=-1e9,envColor=null;
 const listeners=[],resources=[];
 function listen(target,event,fn,opts){target.addEventListener(event,fn,opts);listeners.push(()=>target.removeEventListener(event,fn,opts));}
 const scene=new T.Scene();scene.background=new T.Color(0x08090b);scene.fog=new T.FogExp2(0x090a0d,.023);
 renderer.outputColorSpace=T.SRGBColorSpace;renderer.toneMapping=T.ACESFilmicToneMapping;renderer.toneMappingExposure=1.18;
 renderer.shadowMap.enabled=true;renderer.shadowMap.type=T.PCFSoftShadowMap;renderer.shadowMap.autoUpdate=false;
 const camera=new T.PerspectiveCamera(47.55,1,.1,160),floorY=-3.2,ceilingY=8.2;
 // Seamless, multiscale material maps. No image of the environment is used.
 function materialNoise(x,y,period){
  const ix=Math.floor(x),iy=Math.floor(y),u=smooth(x-ix),v=smooth(y-iy);
  const hash=(a,b)=>{a=(a%period+period)%period;b=(b%period+period)%period;let z=Math.imul(a+321,374761393)^Math.imul(b+657,668265263);z=Math.imul(z^(z>>>13),1274126177);return ((z^(z>>>16))>>>0)/4294967295;};
  return (hash(ix,iy)*(1-u)+hash(ix+1,iy)*u)*(1-v)+(hash(ix,iy+1)*(1-u)+hash(ix+1,iy+1)*u)*v;
 }
 function texture(kind){
  const n=512,bytes=new Uint8Array(n*n*4),height=new Uint8Array(n*n*4),rough=new Uint8Array(n*n*4);
  for(let y=0;y<n;y++)for(let x=0;x<n;x++){
   const u=x/n,v=y/n,noise=f=>materialNoise(u*f,v*f,f);
   const cloud=.42*noise(4)+.30*noise(13)+.18*noise(43)+.10*noise(127);
   const grain=noise(257),aggregate=noise(83);
   const runoff=materialNoise(u*47,v*4,47),pore=Math.pow(Math.max(0,(aggregate-.67)/.33),2);
   const scratches=Math.pow(Math.max(0,(materialNoise(u*7,v*191,191)-.72)/.28),3);
   const floorWear=.50*noise(6)+.32*noise(21)+.18*noise(79);
   const formTie=kind===0?Math.max(0,1-Math.hypot((u-.25)*36,(v-.25)*36),1-Math.hypot((u-.75)*36,(v-.75)*36)):0;
   let val,h,rr;
   if(kind===0){
    val=clamp(28+106*cloud-35*runoff-38*pore-26*formTie,14,106);
    h=clamp(.48+.20*(cloud-.5)+.15*(grain-.5)-.28*pore-.30*formTie,0,1);
    rr=clamp(.66+.29*cloud+.06*grain,0,1);
   }else if(kind===1){
    val=clamp(16+64*floorWear+16*aggregate-18*pore,10,79);
    h=clamp(.50+.17*(floorWear-.5)+.08*(grain-.5)-.11*pore-.06*scratches,0,1);
    rr=clamp(.32+.54*floorWear+.12*pore,0,1);
   }else{
    val=clamp(118+68*cloud-38*pore,83,191);
    h=clamp(.50+.06*(cloud-.5)+.025*(grain-.5)-.042*scratches,0,1);
    rr=clamp(.37+.45*cloud+.12*scratches,0,1);
   }
   const i=(y*n+x)*4;
   bytes.set([Math.round(val),Math.round(val*.98),Math.round(val*.96),255],i);
   const h8=Math.round(h*255),r8=Math.round(rr*255);height.set([h8,h8,h8,255],i);rough.set([r8,r8,r8,255],i);
  }
  function map(data,srgb){const t=new T.DataTexture(data,n,n,T.RGBAFormat);t.wrapS=t.wrapT=T.RepeatWrapping;t.magFilter=T.LinearFilter;t.minFilter=T.LinearMipmapLinearFilter;t.generateMipmaps=true;t.anisotropy=Math.min(8,renderer.capabilities.getMaxAnisotropy());if(srgb)t.colorSpace=T.SRGBColorSpace;t.needsUpdate=true;resources.push(t);return t;}
  return {map:map(bytes,true),bumpMap:map(height,false),roughnessMap:map(rough,false)};
 }
 const concreteMaps=texture(0),stoneMaps=texture(1),chromeMaps=texture(2);
 const concrete=new T.MeshStandardMaterial({...concreteMaps,color:0xccccca,roughness:.96,bumpScale:.16});
 const recess=new T.MeshStandardMaterial({...concreteMaps,color:0x555659,roughness:1,bumpScale:.12});
 const stone=new T.MeshPhysicalMaterial({...stoneMaps,color:0xa1a1a3,metalness:.18,roughness:.68,bumpScale:.055,clearcoat:.18,clearcoatRoughness:.32,transparent:true,opacity:.83,depthWrite:false,envMapIntensity:.20});
 const whiteEmit=new T.MeshStandardMaterial({color:0xffffff,emissive:0xffffff,emissiveIntensity:6,roughness:.3});
 const accentEmit=new T.MeshStandardMaterial({color:0xffffff,emissive:0xffffff,emissiveIntensity:4,roughness:.3});
 const jointWhite=new T.MeshBasicMaterial({color:0x85868a}),jointAccent=new T.MeshBasicMaterial({color:0xffffff});
 const chrome=new T.MeshPhysicalMaterial({...chromeMaps,color:0xc5c8ce,metalness:1,roughness:.30,bumpScale:.016,clearcoat:.27,clearcoatRoughness:.18,envMapIntensity:1.65,side:T.DoubleSide});
 function box(group,w,h,d,x,y,z,material,shadow=true){
  const geometry=new T.BoxGeometry(w,h,d);
  // World-scale formwork rather than stretching one texture over a huge wall.
  if(material===concrete||material===recess){
   const uv=geometry.attributes.uv,normal=geometry.attributes.normal;
   for(let i=0;i<uv.count;i++){const nx=Math.abs(normal.getX(i)),ny=Math.abs(normal.getY(i));uv.setXY(i,uv.getX(i)*(nx?d:w)/4.5,uv.getY(i)*(ny?d:h)/4.5);}
  }
  const m=new T.Mesh(geometry,material);m.position.set(x,y,z);m.castShadow=shadow;m.receiveShadow=true;group.add(m);return m;
 }
 const walls=new T.Group();scene.add(walls);
 box(walls,52,1,90,0,ceilingY+.5,-24,recess,false);
 box(walls,52,ceilingY-floorY,1,0,(ceilingY+floorY)/2,-68,recess);
 for(const side of [-1,1]){
  box(walls,1,ceilingY-floorY,88,side*25.5,(ceilingY+floorY)/2,-23,recess);
  box(walls,10,2.4,88,side*20,ceilingY-1.2,-23,concrete);
  for(const z of [5.7,2.3,-2.4,-12.9,-26.9,-43.9]){
   box(walls,10,9,1.65,side*20,floorY+4.5,z,concrete);
   box(walls,.42,9,.22,side*15.25,floorY+4.5,z+.92,concrete);
  }
 }
 const fixtures=new T.Group();scene.add(fixtures);const accents=[],glows=[];
 const glowData=new Uint8Array(64*64*4);
 for(let y=0;y<64;y++)for(let x=0;x<64;x++){const d=Math.hypot((x-31.5)/31.5,(y-31.5)/31.5),i=(y*64+x)*4;glowData.set([255,255,255,Math.round(255*Math.exp(-d*d*6)*Math.max(0,1-d))],i);}
 const glowTex=new T.DataTexture(glowData,64,64);glowTex.magFilter=T.LinearFilter;glowTex.needsUpdate=true;resources.push(glowTex);
 function fixture(x,z,colored){
  const h=colored?1.1:2.15;box(fixtures,.055,h,.055,x,floorY+h/2+.03,z,colored?accentEmit:whiteEmit,false);
  const light=new T.PointLight(colored?0xffffff:0xfff3e7,colored?58:70,14,2);
  light.position.set(x-Math.sign(x)*.26,floorY+.48,z+.35);fixtures.add(light);if(colored)accents.push(light);
  const sprite=new T.Sprite(new T.SpriteMaterial({map:glowTex,color:colored?0xffffff:0xfff4e8,transparent:true,opacity:colored?.23:.13,blending:T.AdditiveBlending,depthWrite:false}));
  sprite.position.set(x,floorY+.13,z+.09);sprite.scale.set(3.7,2.7,1);fixtures.add(sprite);if(colored)glows.push(sprite);
 }
 for(const side of [-1,1])for(const [i,z] of [6.7,3.3,-1.4,-11.9,-25.9,-42.9].entries())fixture(side*15.25,z,i%2===0);
 for(const x of [-4.5,4.5])box(fixtures,.095,.045,63,x,ceilingY-.07,-17,whiteEmit,false);
 const key=new T.DirectionalLight(0xe7ecf5,1.15);key.position.set(-8,7.8,13);key.target.position.set(0,-1,-4);key.castShadow=true;
 key.shadow.mapSize.set(ultra?2048:1024,ultra?2048:1024);Object.assign(key.shadow.camera,{left:-29,right:29,top:25,bottom:-25,near:1,far:85});key.shadow.camera.updateProjectionMatrix();key.shadow.bias=-.00022;key.shadow.normalBias=.035;key.shadow.radius=3;scene.add(key,key.target);
 const fill=new T.DirectionalLight(0xbec9df,.23);fill.position.set(12,5,-17);scene.add(fill,new T.HemisphereLight(0x9aa5b6,0x171416,.16));
 // Shadowed interior pools of light from above, with physical distance falloff.
 for(const side of [-1,1]){
  const spot=new T.SpotLight(0xe6e9f2,460,43,.61,.78,2);
  spot.position.set(side*8.2,7.8,11);spot.target.position.set(side*13.5,-3.2,1);
  spot.castShadow=true;spot.shadow.mapSize.set(ultra?2048:1024,ultra?2048:1024);
  spot.shadow.bias=-.00015;spot.shadow.normalBias=.045;spot.shadow.radius=4;
  spot.shadow.camera.near=.25;spot.shadow.camera.far=43;scene.add(spot,spot.target);
 }
 const ribbon=makeRibbon(T,ultra?200:144,ultra?80:56),hero=new T.Mesh(ribbon.geometry,chrome);hero.castShadow=true;hero.receiveShadow=true;hero.scale.set(.85,.67,.65);hero.position.set(0,-.35,9.5);scene.add(hero);
 const floorGroup=new T.Group();scene.add(floorGroup);
 const mirror=new Reflector(new T.PlaneGeometry(54,90),{color:0x55565a,textureWidth:1024,textureHeight:512,clipBias:.003,multisample:2});
 mirror.rotation.x=-Math.PI/2;mirror.position.set(0,floorY-.035,-24);floorGroup.add(mirror);
 const tileGeo=new T.PlaneGeometry(2.94,2.94);tileGeo.rotateX(-Math.PI/2);
 const tile=new T.InstancedMesh(tileGeo,stone,18*30);tile.receiveShadow=true;tile.renderOrder=2;const dummy=new T.Object3D();let tileIndex=0;
 for(let x=-27;x<27;x+=3)for(let z=-69;z<21;z+=3){dummy.position.set(x+1.5,floorY,z+1.5);dummy.updateMatrix();tile.setMatrixAt(tileIndex,dummy.matrix);tile.setColorAt(tileIndex,new T.Color().setScalar(.75+.24*(.5+.5*Math.sin(x*1.27+z*.87))));tileIndex++;}
 floorGroup.add(tile);
 // Mip-filtered light coverage on the recessed joint plane. The separate slab
 // geometry remains; light intensity survives minification without flicker.
 function jointMask(accent){
  const n=256,data=new Uint8Array(n*n*4);
  for(let y=0;y<n;y++)for(let x=0;x<n;x++){
   const u=(x+.5)*12/n,v=(y+.5)*12/n;
   const d0=Math.min(u,12-u,v,12-v),d6=Math.min(Math.abs(u-6),Math.abs(v-6));
   const d=accent?d0:d6,alpha=clamp((.045+6/n-d)/(12/n),0,1),i=(y*n+x)*4;
   data.set([255,255,255,Math.round(alpha*255)],i);
  }
  const texture=new T.DataTexture(data,n,n,T.RGBAFormat);texture.wrapS=texture.wrapT=T.RepeatWrapping;texture.repeat.set(4,3);texture.generateMipmaps=true;texture.minFilter=T.LinearMipmapLinearFilter;texture.magFilter=T.LinearFilter;texture.needsUpdate=true;resources.push(texture);return texture;
 }
 for(const [accent,material] of [[true,jointAccent],[false,jointWhite]]){
  material.map=jointMask(accent);material.transparent=true;material.depthWrite=false;
  const mesh=new T.Mesh(new T.PlaneGeometry(48,36),material);mesh.rotation.x=-Math.PI/2;mesh.position.set(0,floorY-.012,-0);mesh.renderOrder=1;floorGroup.add(mesh);
 }
 const cards=new T.Group();scene.add(cards);
 const cardMaterial=new T.MeshBasicMaterial({color:new T.Color(3.2,3.2,3.2),toneMapped:false}),colorCard=new T.MeshBasicMaterial({color:0xffffff,toneMapped:false});
 box(cards,18,.12,4,0,7,5,cardMaterial,false);box(cards,12,3,.12,-7,1,10,cardMaterial,false);
 box(cards,18,2,.12,6,-2,-9,colorCard,false);box(cards,.12,3,9,-11,1,0,colorCard,false);cards.visible=false;
 const cubeTarget=new T.WebGLCubeRenderTarget(128,{type:T.HalfFloatType,generateMipmaps:true,minFilter:T.LinearMipmapLinearFilter});
 const probe=new T.CubeCamera(.1,100,cubeTarget);probe.position.set(0,0,0);scene.add(probe);
 const palette={UP:[.028,.94,.25],DOWN:[1,.018,.065],NEUTRAL:[1,1,1]},keyName="ke-scene-continuity-v1";
 let saved=null;try{const s=JSON.parse(sessionStorage.getItem(keyName)||"null");if(s&&Date.now()-s.savedAt>=0&&Date.now()-s.savedAt<15000&&Number.isFinite(s.phase)&&s.phase>=0&&Array.isArray(s.rgb)&&s.rgb.length===3&&s.rgb.every(v=>Number.isFinite(v)&&v>=0&&v<=1)&&Object.hasOwn(palette,s.tone))saved=s;sessionStorage.removeItem(keyName);}catch(_){}
 let rgb=saved?saved.rgb.slice():palette.NEUTRAL.slice(),from=rgb.slice(),tone=saved?saved.tone:"NEUTRAL",transitionStart=last,viaWhite=false;
 const phaseOffset=saved?saved.phase+(Date.now()-saved.savedAt)/1000-last/1000:0,phase=now=>reduced()?0:Math.max(0,now/1000+phaseOffset);
 function readTone(){const value=document.body.dataset.page==="trade"?document.getElementById("direction")?.textContent.trim().toUpperCase():"";return value==="UP"||value==="DOWN"?value:"NEUTRAL";}
 function updatePalette(now){
  const next=readTone();if(next!==tone){from=rgb.slice();viaWhite=tone!=="NEUTRAL"&&next!=="NEUTRAL";tone=next;transitionStart=now;}
  const t=reduced()?1:clamp((now-transitionStart)/(viaWhite?1600:1100),0,1);
  let a=from,b=palette[tone],u=t;if(viaWhite){if(t<.5){b=palette.NEUTRAL;u=2*t;}else{a=palette.NEUTRAL;u=2*t-1;}}u=smooth(u);rgb=a.map((v,i)=>v+(b[i]-v)*u);
  const c=new T.Color().setRGB(...rgb,T.LinearSRGBColorSpace);accentEmit.emissive.copy(c);accentEmit.color.copy(c);jointAccent.color.copy(c).multiplyScalar(.5);colorCard.color.copy(c).multiplyScalar(2.1);
  for(const l of accents)l.color.copy(c);for(const s of glows)s.material.color.copy(c);
  const css=rgb.map(v=>Math.round(255*Math.pow(v,.4545))).join(" ");status.style.setProperty("--ke-rgb",css);status.setAttribute("data-ke-accent",css);status.setAttribute("data-ke-forecast-tone",tone);
 }
 function capture(now){
  if(envColor&&!reduced()&&now-lastEnv<250)return;
  if(envColor&&Math.max(...rgb.map((v,i)=>Math.abs(v-envColor[i])))<(reduced()?1e-7:.008))return;
  const previous=scene.environment;scene.environment=null;hero.visible=false;floorGroup.visible=false;cards.visible=true;
  try{probe.update(renderer,scene);scene.environment=cubeTarget.texture;envColor=rgb.slice();lastEnv=now;}catch(e){scene.environment=previous;throw e;}finally{hero.visible=true;floorGroup.visible=true;cards.visible=false;}
 }
 function resize(){
  const w=Math.max(1,innerWidth),h=Math.max(1,innerHeight),ratio=Math.min((devicePixelRatio||1)*(ultra?1.25:1),3840/w,2160/h);
  renderer.setPixelRatio(ratio);renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix();camera.projectionMatrix.elements[9]=.30;camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert();
  mirror.getRenderTarget().setSize(Math.max(1,Math.min(1536,Math.round(w*ratio*.65))),Math.max(1,Math.min(864,Math.round(h*ratio*.65))));
  status.setAttribute("data-ke-resolution",canvas.width+"x"+canvas.height);
 }
 function save(){try{sessionStorage.setItem(keyName,JSON.stringify({rgb,tone,phase:phase(performance.now()),savedAt:Date.now()}));}catch(_){}}
 function stop(){stopped=true;if(raf)cancelAnimationFrame(raf);raf=0;}
 function start(){if(failed||document.hidden)return;stopped=false;if(!raf)raf=requestAnimationFrame(draw);}
 let observer=null;
 function dispose(){stop();for(const off of listeners)off();observer?.disconnect();scene.traverse(o=>{o.geometry?.dispose();if(o.material){for(const m of [].concat(o.material))m.dispose();}});for(const t of resources)t.dispose();mirror.getRenderTarget().dispose();cubeTarget.dispose();renderer.dispose();}
 function fail(e){if(failed)return;failed=true;try{dispose();}finally{onFailure(e);}}
 function draw(now){
  raf=0;if(stopped||failed||document.hidden)return;
  try{
   const dt=clamp((now-last)/1000,0,.05);last=now;const k=1-Math.exp(-dt*3);mx+=(px-mx)*k;my+=(py-my)*k;
   if(reduced()){mx=0;my=0;}camera.position.set(mx*.14,-1.5+my*.06,20.5);camera.lookAt(camera.position.x,camera.position.y,0);
   updatePalette(now);ribbon.update(phase(now));capture(now);renderer.shadowMap.needsUpdate=true;renderer.render(scene,camera);
   if(frames===0){const error=renderer.getContext().getError();if(error!==0)throw Error("PBR draw error "+error);}
   canvas.classList.add("ke-ready");status.setAttribute("data-ke-renderer","three-pbr-r180");status.setAttribute("data-ke-architecture","pbr-hall-v25");
   status.setAttribute("data-ke-frame",String(++frames));status.setAttribute("data-ke-time",phase(now).toFixed(3));status.setAttribute("data-ke-motion",reduced()?"reduced":"live");status.setAttribute("data-ke-heartbeat",String(Math.round(now)));
   if(!reduced())raf=requestAnimationFrame(draw);
  }catch(e){fail(e);}
 }
 observer=new MutationObserver(()=>{if(reduced())start();});const direction=document.getElementById("direction");if(direction)observer.observe(direction,{childList:true,subtree:true,characterData:true});
 listen(window,"pointermove",e=>{if(!reduced()){px=clamp(e.clientX/Math.max(1,innerWidth)*2-1,-1,1);py=clamp(1-e.clientY/Math.max(1,innerHeight)*2,-1,1);}},{passive:true});
 listen(window,"blur",()=>{px=py=0;});listen(window,"resize",()=>{try{resize();start();}catch(e){fail(e);}});
 listen(document,"visibilitychange",()=>{if(document.hidden)stop();else start();});listen(mq,"change",()=>start());
 listen(window,"pagehide",()=>{save();stop();});listen(window,"pageshow",start);
 listen(canvas,"webglcontextlost",e=>{e.preventDefault();fail(Error("PBR context lost"));});
 try{resize();if(saved)status.setAttribute("data-ke-scene-restored","true");start();}catch(e){fail(e);}
 return {dispose};
}
