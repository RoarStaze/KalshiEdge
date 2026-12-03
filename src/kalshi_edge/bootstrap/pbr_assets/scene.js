// Real-time physically based environment. No trading state or network access.
const TAU=2*Math.PI, clamp=(x,a,b)=>Math.max(a,Math.min(b,x)), bell=x=>Math.exp(-x*x);
const smooth=x=>{x=clamp(x,0,1);return x*x*(3-2*x);};
// A longitudinally monotonic solid section: no folded-back x coordinates.
export function loft(x,k,t){
 const travel=x*.31-t*.48;
 const center=1.45*bell((x+10)/3.8)-1.25*bell((x+4.7)/3.4)+1.72*bell((x-4.7)/3.8)-.75*bell((x-10.8)/3.3)+.16*Math.sin(travel);
 const width=2.05+.64*bell((x+9)/4.6)+.54*bell((x-9)/5)+.13*Math.sin(x*.39-t*.31);
 const twist=.68*Math.sin(x*.27+.55)+.22*Math.sin(travel)+.14*Math.sin(x*.44+.4);
 const valley=.12+.32*Math.sin(x*.31-t*.23);
 const fold=(1.12+.36*Math.sin(x*.54-t*.39))*bell((k+.30+.27*Math.sin(x*.37-t*.27))/.48)-(.77+.24*Math.sin(x*.48+.8))*bell((k-valley)/.49)+(.34+.60*bell((x-7)/3.4))*bell((k-.70-.15*Math.sin(travel))/.49);
 const y=width*k,z=fold+.28*k*Math.sin(x*.24-t*.24);
 return [x,center+y*Math.cos(twist)-z*Math.sin(twist),.85*Math.sin(x*.24-.5)+y*Math.sin(twist)+z*Math.cos(twist)];
}
export function shellPoint(x,a,t){
 const k=Math.cos(a),p=loft(x,k,t),twist=.68*Math.sin(x*.27+.55)+.22*Math.sin(x*.31-t*.48)+.14*Math.sin(x*.44+.4);
 const thickness=(.32+.24*(1-k*k)+.07*Math.sin(x*.37-t*.37))*Math.sin(a);
 return [p[0],p[1]-thickness*Math.sin(twist),p[2]+thickness*Math.cos(twist)];
}
// Continuous linear-HDR radiance field; broad softboxes, not painted surface stripes.
export function studioRadiance(d,rgb){
 const [x,y,z]=d;
 // Angular softboxes. The long dimension is horizontal; highlights emerge
 // from normal-dependent reflection, never from stripes on the ribbon.
 const softbox=(az,el,w,h)=>{
  const ca=Math.cos(az),sa=Math.sin(az),ce=Math.cos(el),se=Math.sin(el);
  const facing=x*ca*ce+y*se+z*sa*ce;
  if(facing<=0)return 0;
  const u=(-x*sa+z*ca)/facing/w,v=(-x*ca*se+y*ce-z*sa*se)/facing/h;
  return Math.exp(-.5*(u*u+v*v));
 };
 const white=.026+.035*softbox(1.57,.12,1.2,.65)
  +6.8*softbox(2.04,.74,.60,.075)+3.6*softbox(.67,.45,.34,.11)
  +1.9*softbox(1.22,-.64,.57,.09)+.55*softbox(-1.3,.55,.55,.27);
 const tint=3.4*softbox(-.83,.27,.66,.14)+2.1*softbox(2.65,-.38,.48,.18)+.46*softbox(1.25,-.35,1.1,.5);
 return rgb.map((v,i)=>white*(i===2?1.04:1)+tint*(.06+.94*v));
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
 const scene=new T.Scene();scene.background=new T.Color(0x08090b);scene.fog=new T.FogExp2(0x06070a,.019);
 renderer.outputColorSpace=T.SRGBColorSpace;renderer.toneMapping=T.ACESFilmicToneMapping;renderer.toneMappingExposure=1.05;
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
    val=clamp(54+32*cloud-3*runoff-9*pore-10*formTie,38,90);
    h=clamp(.48+.095*(cloud-.5)+.09*(grain-.5)-.15*pore-.16*formTie,0,1);
    rr=clamp(.66+.29*cloud+.06*grain,0,1);
   }else if(kind===1){
    val=clamp(25+25*floorWear+11*aggregate-4*pore,19,65);
    h=clamp(.50+.055*(floorWear-.5)+.025*(grain-.5)-.045*pore-.025*scratches,0,1);
    rr=clamp(.35+.29*floorWear+.04*pore,0,1);
   }else{
    val=clamp(138+34*cloud-5*pore,130,174);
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
 const concrete=new T.MeshStandardMaterial({...concreteMaps,color:0xa7abb1,roughness:.89,bumpScale:.095});
 const recess=new T.MeshStandardMaterial({...concreteMaps,color:0x363940,roughness:1,bumpScale:.045});
 const stone=new T.MeshPhysicalMaterial({...stoneMaps,color:0xa1a1a3,metalness:.18,roughness:.76,bumpScale:.048,clearcoat:.065,clearcoatRoughness:.43,specularIntensity:.40,transparent:true,opacity:.80,depthWrite:false,envMapIntensity:.20});
 const whiteEmit=new T.MeshStandardMaterial({color:0xffffff,emissive:0xffffff,emissiveIntensity:6,roughness:.3});
 const accentEmit=new T.MeshStandardMaterial({color:0xffffff,emissive:0xffffff,emissiveIntensity:4,roughness:.3});
 const jointWhite=new T.MeshBasicMaterial({color:0x85868a}),jointAccent=new T.MeshBasicMaterial({color:0xffffff});
 const chrome=new T.MeshPhysicalMaterial({...chromeMaps,color:0xa8aab1,metalness:.97,roughness:.29,bumpScale:.004,clearcoat:.14,clearcoatRoughness:.20,envMapIntensity:1.18,side:T.DoubleSide});
 // Rounded machined edges catch real light instead of perfectly sharp cuboids.
 function bevelBlock(w,h,d,r){
  const g=new T.BoxGeometry(w,h,d,6,6,6),p=g.attributes.position,n=g.attributes.normal,half=[w/2,h/2,d/2];
  for(let i=0;i<p.count;i++){
   const a=[p.getX(i),p.getY(i),p.getZ(i)].map((v,k)=>{
    const j=Math.round((v/half[k]+1)*3),sgn=j<3?-1:1,m=Math.abs(j-3);
    return m===0?0:sgn*(half[k]-(m===3?0:m===2?r*.30:r));
   });
   const inner=a.map((v,k)=>clamp(v,-half[k]+r,half[k]-r)),delta=a.map((v,k)=>v-inner[k]),len=Math.hypot(...delta);
   if(len>0){const normal=delta.map(v=>v/len);p.setXYZ(i,...inner.map((v,k)=>v+normal[k]*r));n.setXYZ(i,...normal);}
  }
  return g;
 }
 function box(group,w,h,d,x,y,z,material,shadow=true){
  const radius=material===concrete&&Math.min(w,h,d)>.3?Math.min(.085,Math.min(w,h,d)*.12):0;
  const geometry=radius?bevelBlock(w,h,d,radius):new T.BoxGeometry(w,h,d);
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
  box(walls,.46,.30,88,side*14.95,ceilingY-2.42,-23,concrete);
  for(const z of [5.7,2.3,-2.4,-12.9,-26.9,-43.9]){
   box(walls,10,9,1.65,side*20,floorY+4.5,z,concrete);
   box(walls,.42,9,.22,side*15.25,floorY+4.5,z+.92,concrete);
   box(walls,.12,8.85,.12,side*15.02,floorY+4.5,z+.83,recess);
   box(walls,.045,7.6,1.30,side*14.94,floorY+4.3,z,concrete);
   box(walls,9.75,.14,1.78,side*20,floorY+.12,z,recess);
  }
 }
 const fixtures=new T.Group();scene.add(fixtures);const accents=[],glows=[];
 const glowData=new Uint8Array(64*64*4);
 for(let y=0;y<64;y++)for(let x=0;x<64;x++){const d=Math.hypot((x-31.5)/31.5,(y-31.5)/31.5),i=(y*64+x)*4;glowData.set([255,255,255,Math.round(255*Math.exp(-d*d*6)*Math.max(0,1-d))],i);}
 const glowTex=new T.DataTexture(glowData,64,64);glowTex.magFilter=T.LinearFilter;glowTex.needsUpdate=true;resources.push(glowTex);
 function fixture(x,z,colored){
  const h=colored?1.6:2.6;box(fixtures,.034,h,.037,x,floorY+h/2+.03,z,colored?accentEmit:whiteEmit,false);
  const light=new T.PointLight(colored?0xffffff:0xfff3e7,colored?17:30,14,2);
  light.position.set(x-Math.sign(x)*.26,floorY+.48,z+.35);fixtures.add(light);if(colored)accents.push(light);
  const sprite=new T.Sprite(new T.SpriteMaterial({map:glowTex,color:colored?0xffffff:0xfff4e8,transparent:true,opacity:colored?.16:.12,blending:T.AdditiveBlending,depthWrite:false}));
  sprite.position.set(x,floorY+.13,z+.09);sprite.scale.set(4.2,3.4,1);fixtures.add(sprite);if(colored)glows.push(sprite);
 }
 for(const side of [-1,1])for(const [i,z] of [6.7,3.3,-1.4,-11.9,-25.9,-42.9].entries())fixture(side*15.25,z,i%2===0);
 for(const x of [-4.5,4.5])box(fixtures,.095,.045,63,x,ceilingY-.07,-17,whiteEmit,false);
 const key=new T.DirectionalLight(0xe7ecf5,.85);key.position.set(-8,7.8,13);key.target.position.set(0,-1,-4);key.castShadow=true;
 key.shadow.mapSize.set(ultra?2048:1024,ultra?2048:1024);Object.assign(key.shadow.camera,{left:-29,right:29,top:25,bottom:-25,near:1,far:85});key.shadow.camera.updateProjectionMatrix();key.shadow.bias=-.00022;key.shadow.normalBias=.035;key.shadow.radius=3;scene.add(key,key.target);
 const fill=new T.DirectionalLight(0xbec9df,.32);fill.position.set(12,5,-17);scene.add(fill,new T.HemisphereLight(0x9aa5b6,0x171416,.19));
 // Shadowed interior pools of light from above, with physical distance falloff.
 for(const side of [-1,1]){
  const spot=new T.SpotLight(0xe6e9f2,250,43,.61,.85,2);
  spot.position.set(side*8.2,7.8,11);spot.target.position.set(side*13.5,-3.2,1);
  spot.castShadow=true;spot.shadow.mapSize.set(ultra?2048:1024,ultra?2048:1024);
  spot.shadow.bias=-.00015;spot.shadow.normalBias=.045;spot.shadow.radius=4;
  spot.shadow.camera.near=.25;spot.shadow.camera.far=43;scene.add(spot,spot.target);
 }
 // Grazing neutral light picks out the aged faces of the upper structural beams.
 // Fixtures remain fixed in world space when the camera moves.
 for(const side of [-1,1]){
  const wallWash=new T.SpotLight(0xe1e4ef,260,37,.76,.92,2);
  wallWash.position.set(side*10.0,4.9,16);
  wallWash.target.position.set(side*15.5,6.0,5);
  scene.add(wallWash,wallWash.target);
  const lowerWash=new T.SpotLight(0xffffff,48,20,.81,.95,2);
  lowerWash.position.set(side*12.8,floorY+.35,5);
  lowerWash.target.position.set(side*18.5,2.8,2);
  scene.add(lowerWash,lowerWash.target);accents.push(lowerWash);
 }
 const ribbon=makeRibbon(T,ultra?200:144,ultra?80:56),hero=new T.Mesh(ribbon.geometry,chrome);hero.castShadow=true;hero.receiveShadow=true;hero.scale.set(.85,.67,.65);hero.position.set(0,-.35,9.5);scene.add(hero);
 const floorGroup=new T.Group();scene.add(floorGroup);
 // Use the actual reflected scene with a rough, energy-limited optical response.
 const floorShader={...Reflector.ReflectorShader,uniforms:{...Reflector.ReflectorShader.uniforms,texel:{value:new T.Vector2(1/1024,1/512)}},fragmentShader:Reflector.ReflectorShader.fragmentShader
  .replace("varying vec4 vUv;","varying vec4 vUv; uniform vec2 texel;")
  .replace("vec4 base = texture2DProj( tDiffuse, vUv );",`vec2 uv=vUv.xy/vUv.w;
   vec3 sum=texture2D(tDiffuse,uv).rgb*.36;
   sum+=(texture2D(tDiffuse,uv+vec2(texel.x*2.2,0.)).rgb+texture2D(tDiffuse,uv-vec2(texel.x*2.2,0.)).rgb)*.16;
   sum+=(texture2D(tDiffuse,uv+vec2(0.,texel.y*2.2)).rgb+texture2D(tDiffuse,uv-vec2(0.,texel.y*2.2)).rgb)*.16;
   vec4 base=vec4(sum,1.);`)
  .replace("blendOverlay( base.rgb, color )","base.rgb * vec3(.29,.31,.34)")};
 const mirror=new Reflector(new T.PlaneGeometry(54,90),{color:0x3f4147,textureWidth:1024,textureHeight:512,clipBias:.003,multisample:2,shader:floorShader});
 mirror.rotation.x=-Math.PI/2;mirror.position.set(0,floorY-.035,-24);floorGroup.add(mirror);
 const tileGeo=bevelBlock(2.97,.10,2.97,.015);
 const tile=new T.InstancedMesh(tileGeo,stone,18*30);tile.receiveShadow=true;tile.renderOrder=2;const dummy=new T.Object3D();let tileIndex=0;
 for(let x=-27;x<27;x+=3)for(let z=-69;z<21;z+=3){dummy.position.set(x+1.5,floorY-.05,z+1.5);dummy.updateMatrix();tile.setMatrixAt(tileIndex,dummy.matrix);tile.setColorAt(tileIndex,new T.Color().setScalar(.75+.24*(.5+.5*Math.sin(x*1.27+z*.87))));tileIndex++;}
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
 // The studio reflection field is independent of camera position and room occlusion.
 const hdrWidth=ultra?1024:512,hdrHeight=hdrWidth/2;
 const hdrData=new Uint16Array(hdrWidth*hdrHeight*4),hdrBasis=new Float32Array(hdrWidth*hdrHeight*2);
 for(let y=0;y<hdrHeight;y++)for(let x=0;x<hdrWidth;x++){
  const phi=((x+.5)/hdrWidth-.5)*TAU,theta=((y+.5)/hdrHeight-.5)*Math.PI;
  const v=[Math.cos(theta)*Math.cos(phi),Math.sin(theta),Math.cos(theta)*Math.sin(phi)];
  const dark=studioRadiance(v,[0,0,0]),bright=studioRadiance(v,[1,1,1]),i=(y*hdrWidth+x)*2;
  hdrBasis[i]=dark[0];hdrBasis[i+1]=bright[0]-dark[0];
 }
 const hdr=new T.DataTexture(hdrData,hdrWidth,hdrHeight,T.RGBAFormat,T.HalfFloatType);
 hdr.mapping=T.EquirectangularReflectionMapping;hdr.colorSpace=T.LinearSRGBColorSpace;hdr.minFilter=hdr.magFilter=T.LinearFilter;
 const pmrem=new T.PMREMGenerator(renderer);pmrem.compileEquirectangularShader();
 let studioTarget=null;
 const palette={UP:[.028,.94,.25],DOWN:[1,.018,.065],NEUTRAL:[1,1,1]},keyName="ke-scene-continuity-v1";
 let saved=null;try{const s=JSON.parse(sessionStorage.getItem(keyName)||"null");if(s&&Date.now()-s.savedAt>=0&&Date.now()-s.savedAt<15000&&Number.isFinite(s.phase)&&s.phase>=0&&Array.isArray(s.rgb)&&s.rgb.length===3&&s.rgb.every(v=>Number.isFinite(v)&&v>=0&&v<=1)&&Object.hasOwn(palette,s.tone))saved=s;sessionStorage.removeItem(keyName);}catch(_){}
 let rgb=saved?saved.rgb.slice():palette.NEUTRAL.slice(),from=rgb.slice(),tone=saved?saved.tone:"NEUTRAL",transitionStart=last,viaWhite=false;
 const phaseOffset=saved?saved.phase+(Date.now()-saved.savedAt)/1000-last/1000:0,phase=now=>reduced()?0:Math.max(0,now/1000+phaseOffset);
 function readTone(){const value=document.body.dataset.page==="trade"?document.getElementById("direction")?.textContent.trim().toUpperCase():"";return value==="UP"||value==="DOWN"?value:"NEUTRAL";}
 function updatePalette(now){
  const next=readTone();if(next!==tone){from=rgb.slice();viaWhite=tone!=="NEUTRAL"&&next!=="NEUTRAL";tone=next;transitionStart=now;}
  const t=reduced()?1:clamp((now-transitionStart)/(viaWhite?1600:1100),0,1);
  let a=from,b=palette[tone],u=t;if(viaWhite){if(t<.5){b=palette.NEUTRAL;u=2*t;}else{a=palette.NEUTRAL;u=2*t-1;}}u=smooth(u);rgb=a.map((v,i)=>v+(b[i]-v)*u);
  const c=new T.Color().setRGB(...rgb,T.LinearSRGBColorSpace);accentEmit.emissive.copy(c);accentEmit.color.copy(c);jointAccent.color.copy(c).multiplyScalar(.5);
  for(const l of accents)l.color.copy(c);for(const s of glows)s.material.color.copy(c);
  const css=rgb.map(v=>Math.round(255*Math.pow(v,.4545))).join(" ");status.style.setProperty("--ke-rgb",css);status.setAttribute("data-ke-accent",css);status.setAttribute("data-ke-forecast-tone",tone);
 }
 function capture(now){
  if(envColor&&!reduced()&&now-lastEnv<180)return;
  if(envColor&&Math.max(...rgb.map((v,i)=>Math.abs(v-envColor[i])))<(reduced()?1e-7:.018))return;
  for(let i=0,j=0;i<hdrData.length;i+=4,j+=2){
   const base=hdrBasis[j],accent=hdrBasis[j+1];
   for(let k=0;k<3;k++)hdrData[i+k]=T.DataUtils.toHalfFloat(base+accent*rgb[k]);
   hdrData[i+3]=T.DataUtils.toHalfFloat(1);
  }
  hdr.needsUpdate=true;studioTarget=pmrem.fromEquirectangular(hdr,studioTarget);
  if(chrome.envMap!==studioTarget.texture){chrome.envMap=studioTarget.texture;chrome.needsUpdate=true;}
  envColor=rgb.slice();lastEnv=now;
 }
 // Linear HDR scene capture, with a quarter-resolution, separable optical bloom.
 // UI stays outside this pipeline. Only actual high-radiance emitters bloom.
 const sceneTarget=new T.WebGLRenderTarget(1,1,{type:T.HalfFloatType,depthBuffer:true,samples:Math.min(2,renderer.capabilities.maxSamples||0)});
 const bloomExtract=new T.WebGLRenderTarget(1,1,{type:T.HalfFloatType,depthBuffer:false});
 const bloomA=new T.WebGLRenderTarget(1,1,{type:T.HalfFloatType,depthBuffer:false});
 const bloomB=new T.WebGLRenderTarget(1,1,{type:T.HalfFloatType,depthBuffer:false});
 const postScene=new T.Scene(),postCamera=new T.OrthographicCamera(-1,1,1,-1,0,1);
 const postVertex=`varying vec2 vUv;void main(){vUv=uv;gl_Position=vec4(position.xy,0.,1.);}`;
 const extractMaterial=new T.ShaderMaterial({uniforms:{source:{value:sceneTarget.texture},sourceTexel:{value:new T.Vector2()},bloomThreshold:{value:1.15}},
 vertexShader:postVertex,fragmentShader:`
  varying vec2 vUv;uniform sampler2D source;uniform vec2 sourceTexel;uniform float bloomThreshold;
  void main(){vec3 c=vec3(0.);
   for(int i=0;i<4;i++)for(int j=0;j<4;j++){
    vec3 s=texture2D(source,vUv+(vec2(float(i),float(j))-1.5)*sourceTexel).rgb;
    float peak=max(s.r,max(s.g,s.b));c+=min(s,vec3(16.))*smoothstep(bloomThreshold,bloomThreshold+1.,peak);
   }
   gl_FragColor=vec4(c/16.,1.);
  }`,depthTest:false,depthWrite:false,toneMapped:false});
 const blurMaterial=new T.ShaderMaterial({uniforms:{source:{value:null},stepUV:{value:new T.Vector2()}},
 vertexShader:postVertex,fragmentShader:`
  varying vec2 vUv;uniform sampler2D source;uniform vec2 stepUV;
  vec3 lightAt(vec2 p){return texture2D(source,clamp(p,0.,1.)).rgb;}
  void main(){vec3 c=lightAt(vUv)*.227027;
   c+=(lightAt(vUv+stepUV*1.384615)+lightAt(vUv-stepUV*1.384615))*.316216;
   c+=(lightAt(vUv+stepUV*3.230769)+lightAt(vUv-stepUV*3.230769))*.070270;
   gl_FragColor=vec4(c,1.);
  }`,depthTest:false,depthWrite:false,toneMapped:false});
 const compositeMaterial=new T.ShaderMaterial({uniforms:{source:{value:sceneTarget.texture},bloom:{value:bloomB.texture}},
 vertexShader:postVertex,fragmentShader:`
  varying vec2 vUv;uniform sampler2D source,bloom;
  void main(){
   vec3 c=texture2D(source,vUv).rgb+texture2D(bloom,vUv).rgb*.16;
   vec2 p=(vUv-.5)*2.;float vignette=1.-.13*smoothstep(.65,1.40,length(p));
   gl_FragColor=vec4(c*vignette,1.);
   #include <tonemapping_fragment>
   #include <colorspace_fragment>
  }`,depthTest:false,depthWrite:false});
 const screenQuad=new T.Mesh(new T.PlaneGeometry(2,2),blurMaterial);screenQuad.frustumCulled=false;postScene.add(screenQuad);
 function renderCinematic(){
  renderer.setRenderTarget(sceneTarget);renderer.render(scene,camera);
  screenQuad.material=extractMaterial;renderer.setRenderTarget(bloomExtract);renderer.render(postScene,postCamera);
  screenQuad.material=blurMaterial;blurMaterial.uniforms.source.value=bloomExtract.texture;
  blurMaterial.uniforms.stepUV.value.set(1.4/bloomA.width,0);
  renderer.setRenderTarget(bloomA);renderer.render(postScene,postCamera);
  blurMaterial.uniforms.source.value=bloomA.texture;blurMaterial.uniforms.stepUV.value.set(0,1.4/bloomA.height);
  renderer.setRenderTarget(bloomB);renderer.render(postScene,postCamera);
  screenQuad.material=compositeMaterial;renderer.setRenderTarget(null);renderer.render(postScene,postCamera);
 }
 function resize(){
  const w=Math.max(1,innerWidth),h=Math.max(1,innerHeight),ratio=Math.min((devicePixelRatio||1)*(ultra?1.25:1),3840/w,2160/h);
  renderer.setPixelRatio(ratio);renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix();camera.projectionMatrix.elements[9]=.30;camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert();
  mirror.getRenderTarget().setSize(Math.max(1,Math.min(1536,Math.round(w*ratio*.65))),Math.max(1,Math.min(864,Math.round(h*ratio*.65))));
  mirror.material.uniforms.texel.value.set(1/mirror.getRenderTarget().width,1/mirror.getRenderTarget().height);
  sceneTarget.setSize(canvas.width,canvas.height);
  const bw=Math.max(1,Math.ceil(canvas.width/4)),bh=Math.max(1,Math.ceil(canvas.height/4));
  bloomExtract.setSize(bw,bh);bloomA.setSize(bw,bh);bloomB.setSize(bw,bh);
  extractMaterial.uniforms.sourceTexel.value.set(1/canvas.width,1/canvas.height);
  status.setAttribute("data-ke-resolution",canvas.width+"x"+canvas.height);
 }
 function save(){try{sessionStorage.setItem(keyName,JSON.stringify({rgb,tone,phase:phase(performance.now()),savedAt:Date.now()}));}catch(_){}}
 function stop(){stopped=true;if(raf)cancelAnimationFrame(raf);raf=0;}
 function start(){if(failed||document.hidden)return;stopped=false;if(!raf)raf=requestAnimationFrame(draw);}
 let observer=null;
 function dispose(){stop();for(const off of listeners)off();observer?.disconnect();scene.traverse(o=>{o.geometry?.dispose();if(o.material){for(const m of [].concat(o.material))m.dispose();}});for(const t of resources)t.dispose();mirror.getRenderTarget().dispose();studioTarget?.dispose();hdr.dispose();pmrem.dispose();sceneTarget.dispose();bloomExtract.dispose();bloomA.dispose();bloomB.dispose();screenQuad.geometry.dispose();extractMaterial.dispose();blurMaterial.dispose();compositeMaterial.dispose();renderer.dispose();}
 function fail(e){if(failed)return;failed=true;try{dispose();}finally{onFailure(e);}}
 function draw(now){
  raf=0;if(stopped||failed||document.hidden)return;
  // Reserve browser time for input and navigation without changing scene quality.
  if(document.body.dataset.keWorkspace==="true"&&!reduced()&&frames>0&&now-last<1000/30-1){raf=requestAnimationFrame(draw);return;}
  try{
   const dt=clamp((now-last)/1000,0,.05);last=now;const k=1-Math.exp(-dt*3);mx+=(px-mx)*k;my+=(py-my)*k;
   if(reduced()){mx=0;my=0;}camera.position.set(mx*.14,-1.5+my*.06,20.5);camera.lookAt(camera.position.x,camera.position.y,0);
   updatePalette(now);ribbon.update(phase(now));capture(now);renderer.shadowMap.needsUpdate=true;renderCinematic();
   if(frames===0){const gl=renderer.getContext();if(document.body.dataset.keWorkspace==="true")gl.finish();const error=gl.getError();if(error!==0)throw Error("PBR draw error "+error);}
   canvas.classList.add("ke-ready");status.setAttribute("data-ke-renderer","three-pbr-r180");status.setAttribute("data-ke-architecture","pbr-hall-v28");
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
 try{resize();if(saved)status.setAttribute("data-ke-scene-restored","true");status.setAttribute("data-ke-stage","first-frame");start();}catch(e){fail(e);}
 return {dispose};
}
