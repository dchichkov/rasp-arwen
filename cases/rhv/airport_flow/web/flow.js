import {Renderer} from "./render.js";
import {waypointLayer} from "./waypoints.js";
import {gridMesh,ground} from "./mesh.js";

const $=id=>document.getElementById(id),canvas=$("scene");
const state={x:0,y:0,span:.58,az:-.65,pitch:.38,field:"speed",level:2,index:0};
let m,renderer,gl,program,u,vao,windTex,photoTex,parentMesh,parentPhoto,surface,wind;
let markers,parentDomain,coverTexture,fractions,heightTexture;
let requestId=0,playing=false,selected=null,drawId=0,drag=null;
const vertex=`#version 300 es
layout(location=0) in uvec4 record;
layout(location=1) in uvec3 tail;
uniform vec3 focus,rightAxis,upAxis,toward;
uniform vec2 extent;
uniform float base;
out vec3 pos;
flat out int roof;
flat out int side;
void main(){
  const int corner[6]=int[6](0,1,2,2,1,3);
  int k=corner[gl_VertexID]; vec2 f=vec2(k%2,k/2);
  vec3 p=vec3(record.xyz);
  if(p.z>=32768.)p.z-=65536.;
  float a=float(record.w)*f.x,b=float(tail.x)*f.y;
  side=int(tail.y);roof=int(tail.z);
  if(side==0)p.xy+=vec2(a,b);
  else if(side<=2)p.yz+=vec2(a,b);
  else p.xz+=vec2(a,b);
  pos=p;vec3 d=(p+vec3(0,0,base))*.001-focus;
  gl_Position=vec4(dot(d,rightAxis)/extent.x,dot(d,upAxis)/extent.y,-dot(d,toward)/160.,1.);
}`;
const fragment=`#version 300 es
precision highp float;
precision highp isampler2D;
precision highp usampler2D;
in vec3 pos; flat in int roof; flat in int side;
uniform isampler2D wind;
uniform usampler2D groundHeights;
uniform sampler2D photo;
uniform vec2 shape,origin;
uniform int mode;
uniform float spacing;
out vec4 color;
float lineSegment(vec2 p,vec2 a,vec2 b){
  vec2 d=b-a;return length(p-a-d*clamp(dot(p-a,d)/dot(d,d),0.,1.));
}
float h(ivec2 pixel){
  return float(texelFetch(groundHeights,clamp(pixel,ivec2(0),ivec2(shape)-1),0).r);
}
void main(){
  ivec2 cell=clamp(ivec2(floor(pos.xy)),ivec2(0),ivec2(shape)-1);
  vec3 vel=vec3(texelFetch(wind,cell,0).rgb)*.01;
  vec3 aerial=texture(photo,pos.xy/shape).rgb;
  vec3 c=aerial;
  if(mode==3)c=texture(photo,(pos.xy+origin)/3000.).rgb;
  if(mode<2 && roof==0){
    float speed=length(vel.xy);
    float t=clamp(speed/6.,0.,1.);
    vec3 breeze=mix(vec3(.94,.94,.76),vec3(.32,.72,.66),smoothstep(0.,.52,t));
    vec3 field=mix(breeze,vec3(.03,.23,.37),smoothstep(.52,1.,t));
    if(mode==1)field=mix(vec3(.9,.9,.82),vel.z<0.?vec3(.16,.45,.79):vec3(.96,.40,.12),smoothstep(0.,1.1,abs(vel.z)));
    c=mix(field,aerial,.17);
    if(side==0){
      vec2 center=(floor(pos.xy/spacing)+.5)*spacing;
      ivec2 sampleCell=clamp(ivec2(center),ivec2(0),ivec2(shape)-1);
      vec2 arrowVel=vec2(texelFetch(wind,sampleCell,0).rg)*.01;
      if(length(arrowVel)>.2){
        vec2 dir=normalize(arrowVel),off=pos.xy-center;
        vec2 p=vec2(dot(off,dir),dot(off,vec2(-dir.y,dir.x)))/spacing;
        float line=min(lineSegment(p,vec2(-.25,0),vec2(.25,0)),min(lineSegment(p,vec2(.25,0),vec2(.08,.10)),lineSegment(p,vec2(.25,0),vec2(.08,-.10))));
        float ink=1.-smoothstep(.012,.024+fwidth(p.x)*.6,line);c=mix(c,vec3(.09,.19,.19),.8*ink);
      }
    }
  }
  if(roof!=0 && mode<2)c=mix(vec3(.73,.61,.51),aerial,.42);
  if(roof==0){
    vec2 slope=vec2(h(cell+ivec2(4,0))-h(cell-ivec2(4,0)),h(cell+ivec2(0,4))-h(cell-ivec2(0,4)))/8.;
    float lighting=clamp(.64+.98*dot(normalize(vec3(-slope,1.)),normalize(vec3(-.74,.56,.37))),.47,1.28);
    c*=mix(1.,lighting,mode==3?1.:mode==2?.16:.38);
  }
  if(side!=0)c*=roof==0?.96:(side==1 || side==4?.57:.78);
  // Mark the geographic boundary of the one-metre wind calculation.
  vec2 edge=min(pos.xy,shape-pos.xy);
  if(min(edge.x,edge.y)<1.4)c=mix(c,vec3(.14,.35,.28),.75);
  color=vec4(roof==2?vec3(.30,.40,.31):c,1.);
}`;

async function resource(path){
  const response=await fetch(path);
  if(!response.ok)throw Error(path+" returned "+response.status);
  return response;
}
async function gzip(path){
  const response=await resource(path);
  return new Response(response.body.pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
}
async function bitmap(path){
  const img=new Image();img.src=path;await img.decode();return img;
}
function compile(){
  const p=gl.createProgram();
  for(const [kind,src] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]){
    const s=gl.createShader(kind);gl.shaderSource(s,src);gl.compileShader(s);
    if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));
    gl.attachShader(p,s);
  }
  gl.linkProgram(p);if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(p));
  return p;
}
function camera(){
  const ca=Math.cos(state.az),sa=Math.sin(state.az),cp=Math.cos(state.pitch),sp=Math.sin(state.pitch);
  const [nx,ny]=m.shape,ix=Math.max(0,Math.min(nx-1,Math.floor(1000*state.x))),iy=Math.max(0,Math.min(ny-1,Math.floor(1000*state.y)));
  const z=(m.origin[2]+surface[2*(iy*nx+ix)]+4)*.001;
  return {focus:[state.x,state.y,z],rightAxis:[ca,sa,0],upAxis:[-sa*sp,ca*sp,cp],toward:[sa*cp,-ca*cp,sp],
    exag:1,extent:[state.span/2,state.span/2*canvas.clientHeight/canvas.clientWidth]};
}
function draw(){
  drawId=0;if(!wind)return;
  const cam=camera(),[nx,ny]=m.shape;
  renderer.begin(cam);
  // The shared terrain renderer expects the parent photograph on texture unit zero.
  gl.activeTexture(gl.TEXTURE0);
  const cover=state.field==="cover";
  renderer.draw(parentMesh,0,0,cover?coverTexture:parentPhoto,0,1,!cover,1,[0,0,nx*.001,ny*.001],
    cover?[1/3,1/3,m.origin[0]/3000,m.origin[1]/3000]:null,cover?.005:0);
  gl.useProgram(program);gl.bindVertexArray(vao);
  for(const k of ["focus","rightAxis","upAxis","toward"])gl.uniform3fv(u[k],cam[k]);
  gl.uniform2fv(u.extent,cam.extent);gl.uniform1f(u.base,m.origin[2]);gl.uniform2f(u.shape,nx,ny);
  gl.uniform1i(u.mode,["speed","vertical","aerial","cover"].indexOf(state.field));
  gl.uniform2f(u.origin,m.origin[0],m.origin[1]);
  gl.uniform1f(u.spacing,state.span<.35?12:state.span<.9?22:45);
  gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,cover?coverTexture:photoTex);gl.uniform1i(u.photo,0);
  gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,windTex);gl.uniform1i(u.wind,1);
  gl.activeTexture(gl.TEXTURE2);gl.bindTexture(gl.TEXTURE_2D,heightTexture);gl.uniform1i(u.groundHeights,2);
  gl.drawArraysInstanced(gl.TRIANGLES,0,6,m.faces);gl.activeTexture(gl.TEXTURE0);
  markers?.(cam,point=>{
    const cell=point.cells.d04;
    if(!cell)return null;
    const x=(cell[0]+.5)*10-m.origin[0],y=(cell[1]+.5)*10-m.origin[1];
    const ix=Math.floor(x),iy=Math.floor(y);
    const z=ix>=0&&ix<nx&&iy>=0&&iy<ny?m.origin[2]+surface[2*(iy*nx+ix)]:ground(parentDomain,x/1000,y/1000);
    return [x/1000,y/1000,(z+1)/1000];
  });
  $("north").style.transform="rotate("+state.az+"rad)";
  const scale=state.span<.5?25:state.span<1?50:100;
  $("bar").style.width=scale/(1000*state.span)*canvas.clientWidth+"px";$("scale").textContent=scale+" m";
}
function paint(){if(!drawId)drawId=requestAnimationFrame(draw);}
function setField(field){
  state.field=field;
  for(const b of document.querySelectorAll("[data-field]"))b.setAttribute("aria-pressed",String(b.dataset.field===field));
  const vertical=field==="vertical";$("legendTitle").textContent=vertical?"Vertical wind · ft/min":"Horizontal wind · kt";
  $("ramp").style.background=vertical?"linear-gradient(90deg,#2973c9,#e6e6d1,#f5661f)":"linear-gradient(90deg,#efefc2,#52b8a8,#083b5e)";
  $("range").innerHTML=vertical?"<span>−220</span><span>0</span><span>+220</span>":"<span>0</span><span>6</span><span>12</span>";
  $("description").textContent=field==="aerial"?"Aerial imagery on the solid surfaces used by the airflow solver.":"Wind sampled above local ground and colored on the ground. Arrows point downwind. Roofs are shown in their own color.";
  if(field==="cover")$("description").textContent="Material fractions of the 10 m ArWen cells, draped over the 1 m lidar surface. Click a cell to see its composition.";
  document.querySelector(".legend").hidden=field==="aerial"||field==="cover";
  $("level").disabled=field==="aerial"||field==="cover";
  describe();paint();
}
function pick(event){
  const c=camera(),r=canvas.getBoundingClientRect(),px=(2*(event.clientX-r.left)/r.width-1)*c.extent[0],py=(1-2*(event.clientY-r.top)/r.height)*c.extent[1];
  const o=c.focus.map((v,i)=>1000*(v+px*c.rightAxis[i]+py*c.upAxis[i]));
  const [nx,ny,nz]=m.shape;
  for(let z=nz+m.origin[2];z>=m.origin[2];z-=.3){
    const dist=(z-o[2])/c.toward[2],x=Math.floor(o[0]+dist*c.toward[0]),y=Math.floor(o[1]+dist*c.toward[1]);
    if(x<0||y<0||x>=nx||y>=ny)continue;
    const cell=y*nx+x;
    if(z<=m.origin[2]+surface[2*cell+1]){selected=cell;describe();return;}
  }
  selected=null;$("point").textContent="Outside the 1 m airflow grid.";
}
function describe(){
  if(selected===null||!wind)return;
  const off=selected*3,b=surface[2*selected],top=surface[2*selected+1];
  const name=top>b?"Roof "+(top-b)+" m AGL":"Ground";
  if(state.field==="cover"){
    const i=Math.floor((m.origin[0]+selected%m.shape[0])/10);
    const j=Math.floor((m.origin[1]+Math.floor(selected/m.shape[0]))/10);
    const offset=(300*j+i)*m.coverLegend.length;
    const mix=m.coverLegend.map((c,k)=>[c.name,100*fractions[offset+k]]).filter(pair=>pair[1]>=.05).sort((a,b)=>b[1]-a[1]);
    $("point").textContent=name+" · "+mix.map(([label,percent])=>label+" "+Number(percent.toFixed(1))+"%").join(" · ");
    return;
  }
  if(b+state.level<top){$("point").textContent=name+" · sample lies inside this building.";return;}
  const east=wind[off]/100,north=wind[off+1]/100,speed=Math.hypot(east,north);
  const direction=(Math.round(Math.atan2(-east,-north)*180/Math.PI)+360)%360;
  $("point").textContent=name+" · "+(speed*1.94384).toFixed(1)+" kt"+(speed>.15?" from "+direction+"° true":"")+" · "+Math.round(wind[off+2]*1.9685)+" ft/min vertical";
}
function showError(e){playing=false;$("play").setAttribute("aria-label","Play forecast");$("busy").hidden=true;$("err").hidden=false;$("err").textContent=String(e.message||e);}
async function loadFrame(){
  const id=++requestId,s=m.states[state.index],level=state.level;
  $("busy").hidden=false;$("busy").textContent="Loading wind…";
  const v=new Int16Array(await gzip("t"+s.step+"-h"+level+".bin.gz"));if(id!==requestId)return;
  const [nx,ny]=m.shape;if(v.length!==3*nx*ny)throw Error("Incomplete wind plane");
  gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,windTex);gl.pixelStorei(gl.UNPACK_ALIGNMENT,1);
  gl.texImage2D(gl.TEXTURE_2D,0,gl.RGB16I,nx,ny,0,gl.RGB_INTEGER,gl.SHORT,v);gl.activeTexture(gl.TEXTURE0);
  wind=v;const start=m.parentTimes[0].replace(/^(\d+-\d+-\d+)_(\d+)_(\d+)_(\d+)$/,"$1T$2:$3:$4Z");
  $("valid").textContent=new Date(Date.parse(start)+1000*s.seconds).toISOString().slice(11,19);
  $("time").value=state.index;$("busy").hidden=true;describe();paint();
}
function preset(wide){
  const [nx,ny]=m.shape,ox=m.origin[0],oy=m.origin[1];
  Object.assign(state,{x:wide?nx/2000:(1660-ox)/1000,y:wide?ny/2000:(1670-oy)/1000,span:wide?2.1:.58,az:-.65,pitch:wide?.65:.38});
  if(m.siteKind==="ridge")Object.assign(state,{x:nx/2000,y:ny/2000,span:wide?1.7:.55,az:-.55,pitch:wide?.82:.50});
  $("hangars").setAttribute("aria-pressed",!wide);$("airport").setAttribute("aria-pressed",wide);paint();
}
function events(){
  $("hangars").onclick=()=>preset(false);$("airport").onclick=()=>preset(true);
  for(const b of document.querySelectorAll("[data-field]"))b.onclick=()=>setField(b.dataset.field);
  $("level").onchange=e=>{state.level=+e.target.value;loadFrame().catch(showError);};
  $("time").oninput=e=>{playing=false;$("play").setAttribute("aria-label","Play forecast");state.index=+e.target.value;loadFrame().catch(showError);};
  $("play").onclick=async()=>{
    playing=!playing;$("play").setAttribute("aria-label",playing?"Pause forecast":"Play forecast");
    if(!playing)return;
    try{while(playing){state.index=(state.index+1)%m.states.length;await loadFrame();await new Promise(r=>setTimeout(r,250));}}
    catch(e){showError(e);}
  };
  function zoom(f){state.span=Math.min(3,Math.max(.07,state.span*f));paint();}
  $("zoomIn").onclick=()=>zoom(.73);$("zoomOut").onclick=()=>zoom(1.36);
  canvas.onwheel=e=>{e.preventDefault();zoom(Math.exp(Math.min(.5,Math.max(-.5,e.deltaY*.0015))));};
  canvas.oncontextmenu=e=>e.preventDefault();
  canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);drag={x:e.clientX,y:e.clientY,startX:e.clientX,startY:e.clientY};};
  canvas.onpointermove=e=>{
    if(!drag)return;const dx=e.clientX-drag.x,dy=e.clientY-drag.y;drag.x=e.clientX;drag.y=e.clientY;
    if(e.shiftKey||e.buttons===2){const k=state.span/canvas.clientWidth,c=camera();state.x-=k*(dx*c.rightAxis[0]-dy*c.upAxis[0]/Math.max(.1,Math.sin(state.pitch))**2);state.y-=k*(dx*c.rightAxis[1]-dy*c.upAxis[1]/Math.max(.1,Math.sin(state.pitch))**2);}
    else{state.az-=dx*.006;state.pitch=Math.min(1.4,Math.max(.12,state.pitch+dy*.005));}paint();
  };
  canvas.onpointerup=e=>{if(drag&&Math.hypot(e.clientX-drag.startX,e.clientY-drag.startY)<4)pick(e);drag=null;};
  canvas.onpointercancel=()=>{drag=null;};addEventListener("resize",paint);
}
async function start(){
  m=await (await resource("manifest.json")).json();
  if(m.siteKind==="ridge"){
    document.title="Ed Levin · Launch airflow";
    document.querySelector("h1").textContent="Ed Levin";
    document.querySelector(".site p").textContent="300 ft launch · 1 m grid";
    document.querySelector(".site .eyebrow").textContent="California · Diablo Range";
    document.querySelector(".model").textContent="ArWen / Ridge airflow";
    const info=$("point").parentElement;
    info.querySelector("h2").textContent="Ridge airflow";
    info.querySelector("p").textContent="The 1 m solver follows county lidar terrain and classified roofs. The 10 m ArWen forecast supplies the wind. Air temperature stays constant in this inner calculation.";
    $("back").href="../?extent=patch";$("sitesLink").hidden=false;
    $("hangars").textContent="300 ft launch";$("airport").textContent="Ridge";
    $("grid").textContent="1 m launch grid · 10 m terrain outside";
    canvas.setAttribute("aria-label","One-metre ridge wind over Ed Levin");
    $("time").setAttribute("aria-label","Launch simulation time");
    markers=waypointLayer(canvas,m.waypoints);
  }
  const [nx,ny]=m.shape;
  const [geo,mask,terr,img,air]=await Promise.all([gzip("faces.bin.gz"),gzip("surface.bin.gz"),(await resource("d04-terrain.bin")).arrayBuffer(),bitmap("floor.jpg"),bitmap("d04-aerial.jpg")]);
  if(geo.byteLength!==m.faces*14 || mask.byteLength!==nx*ny*2*(m.surfaceBytes||1))throw Error("Incomplete native geometry");
  surface=m.surfaceBytes===2?new Uint16Array(mask):new Uint8Array(mask);
  const ratio=Math.min(devicePixelRatio,2);
  canvas.width=Math.round(canvas.clientWidth*ratio);canvas.height=Math.round(canvas.clientHeight*ratio);
  renderer=new Renderer(canvas);gl=renderer.gl;
  const d={nx:300,ny:300,dx:10,launch:[m.origin[0]/10-.5,m.origin[1]/10-.5],terrain:new Float32Array(terr)};
  parentDomain=d;
  heightTexture=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,heightTexture);
  const heights=new Uint16Array(nx*ny);for(let i=0;i<heights.length;i++)heights[i]=surface[2*i];
  gl.texImage2D(gl.TEXTURE_2D,0,gl.R16UI,nx,ny,0,gl.RED_INTEGER,gl.UNSIGNED_SHORT,heights);
  for(const key of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])gl.texParameteri(gl.TEXTURE_2D,key,gl.NEAREST);
  parentMesh=renderer.mesh(gridMesh(d),true);parentPhoto=renderer.texture(air);photoTex=renderer.texture(img);
  if(m.cover){
    const [map,raw]=await Promise.all([bitmap(m.cover),(await resource(m.materialFractions)).arrayBuffer()]);
    fractions=new Float32Array(raw);
    if(fractions.length!==300*300*m.coverLegend.length)throw Error("Incomplete parent material fractions");
    coverTexture=renderer.texture(map,true);
    document.querySelector('[data-field="cover"]').hidden=false;
  }
  program=compile();u=Object.fromEntries(["focus","rightAxis","upAxis","toward","extent","base","shape","wind","photo","mode","spacing","origin","groundHeights"].map(k=>[k,gl.getUniformLocation(program,k)]));
  vao=gl.createVertexArray();gl.bindVertexArray(vao);
  const vbo=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,vbo);gl.bufferData(gl.ARRAY_BUFFER,new Uint16Array(geo),gl.STATIC_DRAW);
  for(const [i,n,off] of [[0,4,0],[1,3,8]]){gl.enableVertexAttribArray(i);gl.vertexAttribIPointer(i,n,gl.UNSIGNED_SHORT,14,off);gl.vertexAttribDivisor(i,1);}
  windTex=gl.createTexture();gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,windTex);
  for(const k of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])gl.texParameteri(gl.TEXTURE_2D,k,gl.NEAREST);
  gl.activeTexture(gl.TEXTURE0);
  for(const h of m.levels)$("level").add(new Option((h+.5)+" m · "+Math.round((h+.5)/.3048)+" ft AGL",h));
  $("time").max=m.states.length-1;$("time").disabled=$("play").disabled=false;
  state.index=m.states.length-1;preset(false);setField("speed");events();await loadFrame();
}
start().catch(showError);
