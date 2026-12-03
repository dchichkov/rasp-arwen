import {waypointLayer} from "./waypoints.js";
import {VolumeRenderer,shade} from "./volume.js";
import {NativeReplay} from "./replay.js";
import {Renderer} from "./render.js?v=airfield-flow-1";
import {pickGround,updateProbe} from "./probe.js";
import {buildingMesh,edgeDistance,footprint,gridMesh,ground,nestSeam} from "./mesh.js";

const $=id=>document.getElementById(id);
const canvas=$("scene"), clamp=(v,a,b)=>Math.min(b,Math.max(a,v));
const params=new URLSearchParams(location.search);
const survey=["lidar","buildings"].includes(params.get("view"));
let siteMarkers;
let inspectionDomain,roofs,roofRequest;
const state={x:0,y:0,span:12,az:-.64,pitch:.49,exag:2.5,field:0,mode:"volume",frame:0,height:0,
  thresholds:[160,50,40],basemap:params.get("basemap")||(survey?"aerial":"terrain")};
let manifest,renderer,active,patch,previewBounds,volume,job=0,requested="",timer,playing=false,raf=0;
const cache=new Map();
let probe=null,replay=null,replayStyle="",frameToPresent=null;
const replayFps=30;
let playbackRaf=0,replayOrigin=0,replayEpoch=0,lastSlot=-1,replayLoading=false;
let speed=1,rateStart=0,rateFrames=0;
const replayChoices=new Map();
let shown=new Map();
function inner(){return !survey && active?.dx===100 ? patch : null;}
function border(){return active?.dx===100 ? inner()?.bounds??previewBounds : null;}
const fmt=t=>new Date(t).toLocaleTimeString("en-GB",{timeZone:"UTC",hour:"2-digit",minute:"2-digit"});
const swatch=(hex,label)=>'<span><i class="swatch" style="background:'+hex+'"></i>'+label+'</span>';
function fail(error){
  stopPlay(); $("busy").hidden=true; $("err").textContent=String(error.message||error); $("err").hidden=false;
}
async function get(path,type) {
  const r=await fetch(path); if(!r.ok) throw Error("Cannot load "+path+" ("+r.status+")");
  return type==="json"?r.json():r.arrayBuffer();
}
function domainForCamera(){
  const inGrid=d=>Math.abs(state.x/d.dx*1000+d.launch[0]-(d.nx-1)/2)<(d.nx-1)*.48 &&
    Math.abs(state.y/d.dx*1000+d.launch[1]-(d.ny-1)/2)<(d.ny-1)*.48;
  const [region,foothills,ridge]=manifest.domains;
  if(replay)return ridge;
  if(state.span<=20 && inGrid(ridge)) return ridge;
  if(state.span<=58 && inGrid(foothills)) return foothills;
  return region;
}
function levelFor(d){
  if(state.height) return state.height;
  if(state.mode==="slice") return state.span<6?50:d.dx===100?150:d.dx===500?500:1500;
  return state.span<6?300:d.dx===100?500:d.dx===500?3000:6000;
}
function fieldDescription(d){
  if(replay && state.field===0)return "Vertical air speed in 5 ft/min increments. Orange shows rising air and blue shows sinking air.";
  if(replay)return "Spatial variation in vertical wind across 50 m, stored in 5 ft/min increments.";
  const scale=inner()?"local":(d.dx*5/1000).toLocaleString()+" km";
  const width=inner()?" The neighborhood spans 50 m inside the border and 500 m outside.":"";
  return ["Resolved vertical air motion. Warm colors show ascent and blue shows descent.",
    "Rising air at least 0.15 K warmer in virtual potential temperature than its "+scale+" neighborhood at the same elevation."+width,
    "Spatial variation in vertical wind across a "+scale+" neighborhood at the same AGL height. This measures uneven flow."+width][state.field];
}
function syncControls(d,height){
  const slice=state.mode==="slice",threshold=state.thresholds[state.field];
  document.querySelectorAll("[data-field]").forEach(b=>b.setAttribute("aria-pressed",Number(b.dataset.field)===state.field));
  document.querySelectorAll("[data-mode]").forEach(b=>b.setAttribute("aria-pressed",b.dataset.mode===state.mode));
  const preset=inner() && state.span<=3.4 && edgeDistance(inner().bounds,state.x,state.y)>=0?2:d.dx===100?12:d.dx===500?34:88;
  const hills=manifest.eastHillsCamera;
  const atHills=hills && Math.hypot(state.x-hills.x,state.y-hills.y)<.05 && Math.abs(state.span-hills.span)<.05;
  const sites=manifest.sitesCamera;
  const atSites=sites && Math.hypot(state.x-sites.x,state.y-sites.y)<.05 && Math.abs(state.span-sites.span)<.05;
  $("allSites").setAttribute("aria-pressed",Boolean(atSites));
  $("eastHills").setAttribute("aria-pressed",Boolean(atHills));
  document.querySelectorAll("[data-span]").forEach(b=>b.setAttribute("aria-pressed",!atHills && !atSites && Number(b.dataset.span)===preset));
  $("description").textContent=fieldDescription(d);
  $("thresholdControl").hidden=slice; $("threshold").value=threshold; $("thresholdValue").value=threshold+" ft/min";
  $("heightLabel").textContent=slice?"Slice height":"Volume ceiling";
  $("height").options[1].disabled=!slice;
  $("height").value=state.height;
  $("legendTitle").textContent=slice?height.toLocaleString()+" ft AGL slice":"50–"+height.toLocaleString()+" ft AGL";
  if(slice){
    const limit=state.field===2?100:200;
    const up=swatch("#ed713d","≥ "+limit+" ft/min "+(state.field===1?"warm lift":"lift"));
    const down=swatch("#4c98c4","≤ −"+limit+" sink");
    $("legendItems").innerHTML=swatch("#91a386","0")+(state.field===0?up+down:state.field===1?up:
      swatch("#a373c9","≥ "+limit+" ft/min σW"));
  }else{
    $("legendTitle").textContent+=" · Peak along sightline (ft/min)";
    const row=(label,palette,sign)=>'<div class="speedRow"><b>'+label+'</b>'+
      [threshold,threshold+150,threshold+400].map(v=>swatch(shade(palette,v),(sign<0?"−":"")+v)).join("")+'</div>';
    $("legendItems").innerHTML=state.field===0?row("Lift",0,1)+row("Sink",1,-1):
      state.field===1?row("Warm lift",0,1):row("σW",2,1);
  }
  $("grid").textContent=replay?"10 m replay · 100 m terrain outside":inner()?"10 m inside · 100 m outside":d.dx.toLocaleString()+" m grid"+(border()?" · 10 m test footprint":"");
  basemapControls(d);
}
function basemapControls(d){
  const selector=$("basemap");
  $("buildingControl").hidden=!manifest.buildings || (!survey && !inner());
  const hasCover=Boolean(d.cover || inner()?.cover);
  for(const option of selector.options){
    option.disabled=option.value==="cover"?!hasCover:option.value!=="terrain" && !d[option.value];
    if(option.value==="cover")option.hidden=!manifest.coverLegend;
    if(option.value==="sourceCover")option.hidden=!d.sourceCover;
  }
  const selected=state.basemap!=="terrain" && (d[state.basemap] || (state.basemap==="cover" && hasCover))?state.basemap:"terrain";
  selector.value=selected;
  $("coverKey").hidden=selected!=="cover" && selected!=="sourceCover";
  if(manifest.modelSurface){
    $("coverTitle").textContent=selected==="sourceCover"?"Source land cover":manifest.coverTitle;
    $("coverUse").textContent=(selected==="sourceCover"?"Classified source mosaic. ":manifest.coverUsage+" ")+manifest.coverCredit;
  }
  $("basemapControl").hidden=!d.aerial && !d.chart && !hasCover;
  const contour=d.dx===10?5:d.dx===100?25:d.dx===500?50:100;
  $("readout").textContent=(survey?(manifest.inspectionDomain?"ArWen forecast terrain · "+d.dx+" m":"USGS 1 m lidar · 5 m mesh"):inner()?"D03 100 m / D04 10 m":d.id.toUpperCase()+" · "+d.dx+" m forecast")+
    " · "+state.exag+"× vertical"+(selected==="aerial"?" · USDA NAIP 2022 / CDFW":
      selected==="cover" || selected==="sourceCover"?(inner()?" · 5 / 25 m contours":" · "+contour+" m contours"):"");
  if(inner() && selected!=="terrain" && inner()[selected])loadTexture(inner(),selected);
  if(d[selected])loadTexture(d,selected);
}
function loadTexture(d,selected){
  if(selected==="terrain" || d.textures[selected])return;
  d.textures[selected]={};
  const img=new Image();
  img.src=d[selected];
  img.decode().then(()=>{
    d.textures[selected].image=renderer.texture(img,selected==="cover" && Boolean(d.materialFractions));paint();
  }).catch(()=>{
    delete d.textures[selected];
    if((active===d || inner()===d) && state.basemap===selected){
      state.basemap="terrain";basemapControls(d);paint();
      $("err").textContent="Unable to load the selected basemap.";$("err").hidden=false;
    }
  });
}
function view(){
  const a=state.az,p=state.pitch,cp=Math.cos(p),sp=Math.sin(p),sa=Math.sin(a),ca=Math.cos(a);
  const nested=inner(),coarse=ground(active,state.x,state.y);
  const weight=nested?clamp(edgeDistance(nested.bounds,state.x,state.y)/.15,0,1):0;
  const focusHeight=nested?coarse+weight*(ground(nested,state.x,state.y)-coarse):coarse;
  const lift=survey ? .03 : .03+.12*clamp((state.span-2)/8,0,1);
  return {rightAxis:[ca,sa,0],upAxis:[-sa*sp,ca*sp,cp],toward:[sa*cp,-ca*cp,sp],
    focus:[state.x,state.y,focusHeight*state.exag/1000+lift],
    exag:state.exag,extent:[state.span/2,state.span/2*canvas.clientHeight/canvas.clientWidth]};
}
function draw(){
  raf=0;if(!active)return;
  const nested=inner(),bounds=border(),cam=view();
  const showVolume=!survey && state.mode==="volume" && (replay?shown.get(patch)?.mode==="volume":shown.has(active));
  renderer.begin(cam,showVolume?volume:null);
  const layers=nested?[active,nested]:[active];
  function drawLayer(d,mesh,style,offset){
    const tex=d.textures[state.basemap]?.image,photo=Boolean(tex && state.basemap==="aerial");
    const mask=nested?(d===active?1:2):(bounds?3:0);
    const cells=state.basemap==="cover" && d.materialFractions;
    const cover=state.basemap==="cover" || state.basemap==="sourceCover";
    const interval=d.dx===10?.005:d.dx===100?.025:d.dx===500?.05:.1;
    renderer.draw(mesh,style,offset,tex,state.field,state.field===2?100:200,photo,mask,bounds,cells?d.cellUv:null,cover?interval:0);
  }
  for(const d of layers)drawLayer(d,d.mesh,0,0);
  if(nested && manifest.airportFlowBoundsKm){
    renderer.draw(nested.mesh,3,.0005,null,0,1,false,5,manifest.airportFlowBoundsKm);
  }
  if(nested)renderer.draw(nested.seam,0,0,null,0,1,false,4,bounds);
  if((survey || nested) && roofs && $("buildings").checked){
    const tex=inspectionDomain.textures[state.basemap]?.image;
    renderer.draw(roofs,2,0,tex,0,1,Boolean(tex && state.basemap==="aerial"));
  }
  if(!survey && state.mode==="slice"){
    const offset=levelFor(active)*.0003048;
    for(const d of layers){
      const mesh=shown.get(d)?.slice;
      if(mesh)drawLayer(d,mesh,1,offset);
    }
    if(nested && shown.has(nested) && !replay)renderer.draw(nested.seam,0,offset,null,0,1,false,4,bounds);
  }else if(showVolume){
    volume.draw(cam,manifest.heightsFt.indexOf(levelFor(active)),state.thresholds[state.field]);
  }
  if(replay && frameToPresent!==null){
    const i=frameToPresent;frameToPresent=null;
    $("valid").textContent=replay.time(i)+" UTC";$("time").value=i;
    if(playing){
      const now=performance.now();
      rateFrames++;
      if(now-rateStart>=1000){
        $("replayRate").textContent=(1000*rateFrames/(now-rateStart)).toFixed(1)+" FPS";
        rateStart=now;rateFrames=0;
      }
    }
  }
  const delta=[-state.x,-state.y,ground(nested||active,0,0)*state.exag/1000-cam.focus[2]];
  const dot=(a,b)=>a.reduce((sum,v,i)=>sum+v*b[i],0);
  const mx=(1+dot(delta,cam.rightAxis)/cam.extent[0])*canvas.clientWidth/2;
  const my=(1-dot(delta,cam.upAxis)/cam.extent[1])*canvas.clientHeight/2;
  $("marker").hidden=mx<5||my<30||mx>canvas.clientWidth-60||my>canvas.clientHeight-48;
  $("marker").style.left=mx+"px"; $("marker").style.top=my+"px";
  if(siteMarkers){
    $("marker").hidden=true;
    siteMarkers(cam,point=>{
      const grid=nested && point.cells[nested.id]?nested:active,ij=point.cells[grid.id];
      if(!ij)return null;
      const x=(ij[0]-grid.launch[0])*grid.dx/1000,y=(ij[1]-grid.launch[1])*grid.dx/1000;
      return [x,y,ground(grid,x,y)*state.exag/1000];
    });
  }
  $("probeDot").hidden=!probe;
  if(probe){
    const {domain:d,ij:[i,j]}=probe, delta=[(i-d.launch[0])*d.dx/1000-cam.focus[0],
      (j-d.launch[1])*d.dx/1000-cam.focus[1],d.terrain[3*(j*d.nx+i)]*cam.exag/1000-cam.focus[2]];
    $("probeDot").style.left=(1+dot(delta,cam.rightAxis)/cam.extent[0])*canvas.clientWidth/2+"px";
    $("probeDot").style.top=(1-dot(delta,cam.upAxis)/cam.extent[1])*canvas.clientHeight/2+"px";
  }
  $("north").style.transform="rotate("+Math.atan2(cam.rightAxis[1],cam.upAxis[1])+"rad)";
  const desired=state.span*82/canvas.clientWidth, order=10**Math.floor(Math.log10(desired));
  const km=([1,2,5].filter(v=>v*order<=desired).pop()||1)*order;
  $("bar").style.width=(km/state.span*canvas.clientWidth)+"px";
  $("scale").textContent=km>=1?km+" km":Math.round(km*1000)+" m";
}
function paint(){if(!raf)raf=requestAnimationFrame(draw);}
async function getFrame(d,i) {
  const name=d.id+"-"+i+".bin";
  if(!cache.has(name)){
    cache.set(name,Promise.all([get(name),get(d.id+"-"+i+"-wind.bin")]).then(([buffer,windBuffer])=>{
      const data=new Int16Array(buffer),wind=new Float32Array(windBuffer);
      if(wind.length!==2*d.nx*d.ny)throw Error("Incomplete surface winds "+name);
      if(data.length!==d.nx*d.ny*manifest.heightsFt.length*3) throw Error("Incomplete forecast frame "+name);
      return {values:data,wind};
    }).catch(error=>{cache.delete(name);throw error;}));
    if(cache.size>8) cache.delete(cache.keys().next().value);
  }
  return cache.get(name);
}
function showMaterials(){
  const target=$("materialReadout"),point=probe,d=point?.domain;
  target.hidden=true;
  if(!d?.materialFractions)return;
  function display(values){
    if(point!==probe)return;
    const classes=manifest.coverLegend, width=classes.length;
    const index=(point.ij[1]*d.nx+point.ij[0])*width;
    const parts=classes.map((item,i)=>[item.name,100*values[index+i]])
      .filter(([,p])=>p>=.05).sort((a,b)=>b[1]-a[1]);
    target.textContent="Surface · cell "+(point.ij[0]+1)+", "+(point.ij[1]+1)+" · "+parts.map(([name,p])=>name+" "+p.toFixed(1)+"%").join(" · ");
    target.hidden=false;
  }
  if(d.fractionValues){display(d.fractionValues);return;}
  d.pendingFractions??=get(d.materialFractions).then(buffer=>{
    const values=new Float32Array(buffer);
    if(values.length!==d.nx*d.ny*manifest.coverLegend.length)throw Error("Incomplete surface fractions for "+d.id);
    d.fractionValues=values;return values;
  }).catch(error=>{d.pendingFractions=null;throw error;});
  d.pendingFractions.then(display).catch(fail);
}
function showProfile(){
  const d=probe?.domain||active,frame=shown.get(d);
  updateProbe(d,probe?.ij,frame?.values,manifest.heightsFt,state.field,frame?.wind,Boolean(replay));
  showMaterials();
}
function selectReplay(field){
  const choice=replayChoices.get(field);
  if(!choice || (replay && state.field===field))return;
  ++job;clearTimeout(timer);frameToPresent=null;
  if(replay)replay.close();
  replay=new NativeReplay(choice.index,choice.url);
  state.field=field;requested="";replayStyle="";shown.clear();
  if(probe)showProfile();
  replayLoading=false;
  if(playing)startReplayClock();
  $("archiveLink").href=new URL(choice.index.file,choice.url);
  const address=new URL(location.href);
  address.searchParams.set("field",field===0?"lift-sink":"turbulence");
  history.replaceState(null,"",address);
}
function refreshReplay(playbackTick=false){
  active=domainForCamera();
  const height=levelFor(active),top=manifest.heightsFt.indexOf(height);
  const style=[state.field,state.mode,height,state.thresholds[state.field],state.basemap,state.exag,state.span<=3.4].join("/");
  if(style!==replayStyle){replayStyle=style;syncControls(active,height);}
  const key=[state.frame,state.mode,top].join("/");
  if(key===requested){
    if(playbackTick && !replayLoading)frameToPresent=state.frame;
    paint();return;
  }
  const id=++job,i=state.frame;
  requested=key;
  if(!shown.size){$("busy").hidden=false;$("busy").textContent="Loading NetCDF replay…";}
  function present(codes){
    if(id!==job)return;
    replayLoading=false;
    const mode=state.mode;
    if(mode==="volume")volume.prepareReplay(patch,codes,manifest.heightsFt,state.field);
    else renderer.replaySlice(patch.mesh,codes,top,patch.nx*patch.ny);
    shown.set(patch,{values:codes,mode,slice:mode==="slice"?patch.mesh:null});
    frameToPresent=i;
    $("busy").hidden=true;$("err").hidden=true;
    if(probe)showProfile();
    paint();
  }
  const cached=replay.cache.get(i);
  if(cached)present(cached);
  else{
    replayLoading=true;
    replay.frame(i).then(present).catch(e=>{
      if(id===job){replayLoading=false;requested="";fail(e);}
    });
  }
}
function refresh(){
  if(!manifest || !renderer)return;
  if(survey){
    active=inspectionDomain;basemapControls(active);paint();return;
  }
  if(replay){refreshReplay();return;}
  const d=domainForCamera(),height=levelFor(d),top=manifest.heightsFt.indexOf(height);
  if(active!==d)probe=null;
  active=d;syncControls(d,height);paint();
  const key=[d.id,state.frame,state.field,state.mode,top,state.thresholds[state.field]].join("/");
  if(key===requested)return;
  requested=key; const id=++job;
  for(const record of shown.values())if(record.slice)renderer.dispose(record.slice);
  shown.clear();showProfile();
  clearTimeout(timer);$("err").hidden=true;
  $("busy").hidden=false;$("busy").textContent="Loading field…";
  $("valid").textContent=fmt(manifest.times[state.frame])+" UTC";$("time").value=state.frame;
  const nested=inner(),domains=nested?[d,nested]:[d];
  Promise.all(domains.map(layer=>getFrame(layer,state.frame))).then(frames=>{
    if(id!==job)return;
    domains.forEach((layer,i)=>{
      const record={...frames[i]};shown.set(layer,record);
      if(state.mode==="slice"){
        const vertices=layer.base.vertices.slice(),plane=layer.nx*layer.ny;
        for(let j=0;j<plane;j++)vertices[8*j+7]=record.values[3*(top*plane+j)+state.field];
        record.slice=renderer.mesh({vertices,indices:layer.base.indices},true);
      }
    });
    showProfile();$("busy").hidden=true;
    if(state.mode==="volume"){
      const child=nested?{domain:nested,values:frames[1].values}:null;
      volume.prepare(d,frames[0].values,state.field,manifest.heightsFt,child);
      $("busy").hidden=volume.maxByLevel.slice(0,top+1).some(v=>v>=state.thresholds[state.field]);
      if(!$("busy").hidden)$("busy").textContent="No volumes reach this minimum";
    }
    paint();if(playing)schedule();
  }).catch(e=>{if(id===job)fail(e);});
}
function stopPlay(){
  cancelAnimationFrame(playbackRaf);
  if(replay && playing && shown.has(patch)){
    ++job;frameToPresent=null;replayLoading=false;
    state.frame=Number($("time").value);requested="";
    refreshReplay();
  }
  playing=false;clearTimeout(timer);$("play").setAttribute("aria-label","Play forecast");
  if(replay){$("replayRate").textContent="20 Hz recording · 30 FPS target";paint();}
}
function schedule(){
  clearTimeout(timer);
  timer=setTimeout(()=>{state.frame=(state.frame+1)%manifest.times.length;refresh();},850);
}
function sampleAt(slot){
  return (replayOrigin+Math.round(slot*1000*speed/(replayFps*replay.index.stepMs)))%replay.count;
}
function prefetchSamples(slot){
  for(let n=1;n<=4 && replay.pending.size<6;n++){
    replay.frame(sampleAt(slot+n)).catch(()=>{});
  }
}
function replayTick(now){
  if(!playing)return;
  const slot=Math.floor((now-replayEpoch)*replayFps/1000);
  if(slot>lastSlot && !replayLoading){
    lastSlot=slot;state.frame=sampleAt(slot);
    refreshReplay(true);
    if(frameToPresent!==null){cancelAnimationFrame(raf);draw();}
    prefetchSamples(slot);
  }
  playbackRaf=requestAnimationFrame(replayTick);
}
function startReplayClock(){
  cancelAnimationFrame(playbackRaf);
  replayOrigin=state.frame;replayEpoch=rateStart=performance.now();
  lastSlot=0;rateFrames=0;
  prefetchSamples(0);playbackRaf=requestAnimationFrame(replayTick);
}
function play(){
  if(playing){stopPlay();return;}
  playing=true;
  $("play").setAttribute("aria-label","Pause forecast");
  if(replay)startReplayClock();else schedule();
}
let cameraAnimation=0,cameraTarget=null;
function stopCamera(){
  cancelAnimationFrame(cameraAnimation);cameraAnimation=0;cameraTarget=null;
}
function easeCamera(target){
  stopCamera();
  if(matchMedia("(prefers-reduced-motion: reduce)").matches){
    Object.assign(state,target);refresh();return;
  }
  const start=performance.now(),from={...state};
  cameraTarget=target;
  const tick=now=>{
    const t=clamp((now-start)/240,0,1),w=1-Math.pow(1-t,3);
    for(const key of Object.keys(target)){
      state[key]=key==="span"?from.span*Math.pow(target.span/from.span,w):from[key]+(target[key]-from[key])*w;
    }
    if(t===1){Object.assign(state,target);cameraTarget=null;}
    refresh();
    if(t<1)cameraAnimation=requestAnimationFrame(tick);
  };
  cameraAnimation=requestAnimationFrame(tick);
}
function zoom(factor){
  const span=clamp((cameraTarget?.span??state.span)*factor,survey || patch ? .18 : 1.3,survey ? 5 : replay ? 15 : 135);
  easeCamera({span});
}
function move(dx,dy,pan){
  if(!active)return;
  if(pan){
    const v=view(),k=state.span/canvas.clientWidth,s=Math.sin(state.pitch);
    const maxX=survey?1.45:replay?3:54,maxY=survey?1.45:replay?3:41;
    state.x=clamp(state.x-k*(dx*v.rightAxis[0]-dy*v.upAxis[0]/(s*s)),-maxX,maxX);
    state.y=clamp(state.y-k*(dx*v.rightAxis[1]-dy*v.upAxis[1]/(s*s)),-maxY,maxY);
  }else{state.az-=dx*.008;state.pitch=clamp(state.pitch+dy*.006,.16,1.48);}
  refresh();
}
function events(){
  $("play").onclick=play;$("time").oninput=e=>{stopPlay();state.frame=+e.target.value;refresh();};
  $("speed").onchange=e=>{
    speed=Number(e.target.value);
    if(playing){
      state.frame=Number($("time").value);
      refreshReplay();startReplayClock();
    }
  };
  $("height").onchange=e=>{state.height=+e.target.value;refresh();};
  $("threshold").oninput=e=>{state.thresholds[state.field]=+e.target.value;refresh();};
  $("basemap").onchange=e=>{
    state.basemap=e.target.value;
    const url=new URL(location.href);url.searchParams.set("basemap",state.basemap);history.replaceState(null,"",url);
    $("err").hidden=true;basemapControls(active);paint();
  };
  $("exag").onchange=e=>{state.exag=+e.target.value;refresh();};
  document.querySelectorAll("[data-field]").forEach(b=>b.onclick=()=>{
    const field=Number(b.dataset.field);
    if(replay)selectReplay(field);else state.field=field;
    refresh();
  });
  document.querySelectorAll("[data-mode]").forEach(b=>b.onclick=()=>{
    state.mode=b.dataset.mode;if(state.mode==="volume" && state.height===50)state.height=75;refresh();
  });
  document.querySelectorAll("[data-span]").forEach(b=>b.onclick=()=>{
    easeCamera({span:+b.dataset.span,x:0,y:0,pitch:.49,az:-.64});
  });
  $("zoomIn").onclick=()=>zoom(.65);$("zoomOut").onclick=()=>zoom(1/.65);
  canvas.addEventListener("wheel",e=>{e.preventDefault();zoom(Math.exp(clamp(e.deltaY,-240,240)*.0028));},{passive:false});
  const pointers=new Map();let pinch=0,start=null;
  canvas.onpointerdown=e=>{stopCamera();canvas.setPointerCapture(e.pointerId);pointers.set(e.pointerId,[e.clientX,e.clientY]);
    start=pointers.size===1 && e.button===0 && !e.shiftKey?[e.clientX,e.clientY]:null;};
  canvas.onpointermove=e=>{
    const old=pointers.get(e.pointerId);if(!old)return;
    pointers.set(e.pointerId,[e.clientX,e.clientY]);
    if(start && Math.hypot(e.clientX-start[0],e.clientY-start[1])>4)start=null;
    if(pointers.size===2){
      const [a,b]=pointers.values(),d=Math.hypot(a[0]-b[0],a[1]-b[1]);
      if(pinch && d>0)zoom(pinch/d);pinch=d;
    }else move(e.clientX-old[0],e.clientY-old[1],e.shiftKey||e.buttons===2);
  };
  canvas.onpointerup=e=>{
    if(start && pointers.size===1 && active){
      const rect=canvas.getBoundingClientRect();
      probe=pickGround(active,view(),2*(e.clientX-rect.left)/rect.width-1,1-2*(e.clientY-rect.top)/rect.height,inner());
      if(replay && probe?.domain!==patch)probe=null;
      if(survey){
        $("profile").hidden=!probe;
        if(probe){
          showMaterials();
          const elevation=active.terrain[3*(probe.ij[1]*active.nx+probe.ij[0])];
          $("elev").textContent=Math.round(elevation/.3048).toLocaleString()+(manifest.inspectionDomain?" ft MSL · ":" ft NAVD88 · ")+elevation.toFixed(1)+" m";
        }
      }else showProfile();
      paint();
    }
    pointers.delete(e.pointerId);pinch=0;start=null;
  };
  canvas.onpointercancel=e=>{pointers.delete(e.pointerId);pinch=0;start=null;};
  $("closeProbe").onclick=()=>{probe=null;$("profile").hidden=true;paint();};
  canvas.oncontextmenu=e=>e.preventDefault();
  canvas.onkeydown=e=>{
    const moves={ArrowLeft:[-12,0],ArrowRight:[12,0],ArrowUp:[0,-12],ArrowDown:[0,12]};
    if(moves[e.key]){e.preventDefault();move(...moves[e.key],e.shiftKey);}
    if(["+","=","-"].includes(e.key)){e.preventDefault();zoom(e.key==="-"?1.25:.8);}
  };
  new ResizeObserver(paint).observe(canvas);
}
async function init(){
  renderer=new Renderer(canvas);
  if(!survey)volume=new VolumeRenderer(renderer.gl);
  const m=await get("manifest.json","json");
  if(m.defaultForecast && !params.has("archive")){
    const target=new URL(m.defaultForecast,location.href);target.search=location.search;location.replace(target);return;
  }
  if(m.waypoints)siteMarkers=waypointLayer(canvas,m.waypoints);
  if(m.updatedForecast){$("updatedForecast").href=m.updatedForecast;$("updatedForecast").hidden=false;}
  if(m.site){
    document.title=m.site.name+" · RASP Ridge Explorer";
    document.querySelector(".site h1").textContent=m.site.name;
    document.querySelector(".site .eyebrow").textContent="California · "+m.site.region;
    document.querySelector("#marker span").textContent=m.site.name;
  }
  inspectionDomain=m.inspectionDomain?m.domains.find(d=>d.id===m.inspectionDomain):m.survey;
  if(survey && !inspectionDomain)throw Error("This export has no inspection view.");
  if(m.coverLegend){
    $("coverTitle").textContent=m.coverTitle || "San José surface cover · 2012";
    for(const item of m.coverLegend){
      const label=document.createElement("span"),dot=document.createElement("i");
      dot.className="swatch";dot.style.background=item.color;label.append(dot,item.name);$("coverClasses").append(label);
    }
    $("coverUse").textContent=[m.coverUsage,m.coverCredit].filter(Boolean).join(" · ");
  }
  if(m.modelSurface){
    if(!survey && !params.has("basemap"))state.basemap="cover";
    state.exag=1;$("exag").value="1";
    $("fractionFile").hidden=false;$("fractionFile").href=m.modelSurface;
  }
  if(!["terrain","chart","aerial","cover","sourceCover"].includes(state.basemap))state.basemap="terrain";
  await Promise.all((survey?[inspectionDomain]:m.domains).map(async d=>{
    d.terrain=new Float32Array(await get(d.id+"-terrain.bin"));
    if(d.terrain.length!==3*d.nx*d.ny)throw Error("Incomplete terrain "+d.id);
    d.minZ=Infinity;d.maxZ=-Infinity;
    for(let i=0;i<d.terrain.length;i+=3){d.minZ=Math.min(d.minZ,d.terrain[i]/1000);d.maxZ=Math.max(d.maxZ,d.terrain[i]/1000);}
    d.base=gridMesh(d);d.mesh=renderer.mesh(d.base,true);
    d.textures={};
    d.cellUv=[1000/(d.dx*d.nx),1000/(d.dx*d.ny),(d.launch[0]+.5)/d.nx,(d.launch[1]+.5)/d.ny];
  }));
  manifest=m;
  if(m.inspectionDomain){
    state.exag=1;$("exag").value="1";
  }
  if(m.airportFlowComparison && !m.airportFlow){
    $("flowLink").href=m.airportFlowComparison;$("flowLink").hidden=false;
    $("flowLink").textContent="Compare 1 m hangar airflow →";
  }
  if(m.airportFlow){
    $("flowLink").href=m.airportFlow;$("flowLink").hidden=false;
    if(m.flowLabel){$("flowLink").textContent=m.flowLabel+" →";$("airfieldZoom").textContent="1 m launch ↗";}
    $("airfieldZoom").hidden=false;$("airfieldZoom").onclick=()=>location.assign(m.airportFlow);
    if(params.get("view")==="airfield"){location.replace(m.airportFlow);return;}
  }
  $("surveyLink").hidden=!inspectionDomain;
  if(m.inspectionDomain && !m.buildings)$("surveyLink").textContent="Inspect forecast ground →";
  if(m.buildings){
    $("surveyLink").href="?view=buildings";
    $("surveyLink").textContent="Inspect lidar buildings →";
    const toggle=$("buildings");
    toggle.checked=params.has("buildings")?params.get("buildings")==="1":survey;
    async function toggleRoofs(){
      if(toggle.checked && !roofs){
        roofRequest??=get(m.buildings).then(bytes=>renderer.mesh(buildingMesh(bytes,inspectionDomain),true));
        try{roofs=await roofRequest;}catch(error){roofRequest=null;toggle.checked=false;fail(error);return;}
      }
      paint();
    }
    toggle.onchange=()=>{
      const url=new URL(location.href);url.searchParams.set("buildings",toggle.checked?"1":"0");
      history.replaceState(null,"",url);toggleRoofs();
    };
    if(toggle.checked)await toggleRoofs();
  }
  if(survey){
    document.body.classList.add("survey");

    Object.assign(state,m.buildings?{span:.85,x:.16,y:.17,exag:1}:{span:2.1,exag:1});
    $("exag").value=1;
    $("surveyLink").href="./?basemap=aerial";$("surveyLink").textContent="Return to forecast →";
    $("grid").textContent=m.inspectionDomain?inspectionDomain.dx+" m forecast terrain":"5 m terrain mesh";
    $("date").textContent=m.buildings || !m.inspectionDomain?"Santa Clara County · 2020 lidar":"Forecast terrain";
    document.querySelector(".model").textContent=m.buildings?"Lidar buildings / Visual reference":m.inspectionDomain?"ArWen / Model ground":"USGS / Bare-earth survey";
    document.querySelector("#profile strong").textContent=m.inspectionDomain?"Forecast ground elevation":"Survey elevation";
    document.querySelector(".profileHeader").hidden=true;
    $("busy").hidden=true;events();refresh();return;
  }
  $("patchLink").hidden=!m.has10mBenchmark;
  patch=m.domains.find(d=>d.dx===10);
  if(patch){
    patch.bounds=footprint(patch);
    patch.seam=renderer.mesh(nestSeam(m.domains.find(d=>d.dx===100),patch));
    document.querySelector('[data-span="2"]').hidden=false;
    Object.assign(state,{span:7,exag:1,basemap:params.get("basemap")||(m.modelSurface?"cover":patch.aerial?"aerial":"terrain")});
    $("exag").value=1;
    document.querySelector(".model").textContent="ArWen / 10 m test run";
  }
  if(m.has10mBenchmark && !patch){
    get("10m/manifest.json","json").then(test=>{
      if(test.nativeReplay || test.nativeLiftSinkReplay){
        $("replayLink").href=test.nativeLiftSinkReplay?"10m/?view=replay&field=lift-sink":"10m/?view=replay";$("replayLink").hidden=false;
      }
      const domain=test.domains.find(d=>d.dx===10);
      if(domain){previewBounds=footprint(domain);refresh();}
    }).catch(()=>{}); // The benchmark is an optional separate local export.
  }
  const replayView=params.get("view")==="replay";
  if(m.sitesCamera && !replayView){
    $("allSites").hidden=false;$("allSites").onclick=()=>easeCamera(m.sitesCamera);
    if(params.get("extent")==="sites")Object.assign(state,m.sitesCamera);
  }
  if(m.eastHillsCamera && !replayView){
    $("eastHills").hidden=false;
    $("eastHills").onclick=()=>easeCamera(m.eastHillsCamera);
    if(params.get("extent")==="hills")Object.assign(state,m.eastHillsCamera);
  }
  $("replayLink").hidden=!m.nativeReplay && !m.nativeLiftSinkReplay;
  if(m.nativeLiftSinkReplay)$("replayLink").href="?view=replay&field=lift-sink";
  if(replayView){
    const archives=[[0,m.nativeLiftSinkReplay],[2,m.nativeReplay]].filter(([,path])=>path);
    if(!patch || !archives.length)throw Error("No native replay is attached to this export.");
    await Promise.all(archives.map(async([field,path])=>{
      const url=new URL(path,location.href),index=await get(url,"json");
      if(index.shape.join()!==[m.heightsFt.length,patch.ny,patch.nx].join() ||
         index.heightsFt.join()!==m.heightsFt.join() || Boolean(index.signed)!==(field===0))
        throw Error("Replay field, grid or heights differ from the viewer");
      replayChoices.set(field,{url,index});
    }));
    if(archives.length===2){
      const a=replayChoices.get(0).index,b=replayChoices.get(2).index;
      if(a.start!==b.start || a.stepMs!==b.stepMs || a.chunks.length!==b.chunks.length)
        throw Error("Replay timelines differ");
    }
    const field=params.get("field")==="lift-sink"?0:params.get("field")==="turbulence"?2:(m.nativeReplay?2:0);
    if(!replayChoices.has(field))throw Error("The selected replay field is unavailable.");
    selectReplay(field);
    $("speedControl").hidden=false;
    $("replayRate").hidden=false;
    Object.assign(state,{mode:"volume",span:3.1,height:300,frame:0});
    document.querySelector(".model").textContent="ArWen / Native-step replay";
    document.querySelectorAll("[data-field]").forEach(b=>b.hidden=!replayChoices.has(Number(b.dataset.field)));
    document.querySelectorAll('[data-span="34"],[data-span="88"]').forEach(b=>b.hidden=true);
    $("surveyLink").hidden=!m.buildings;
    $("replayLink").href="./";$("replayLink").textContent="Return to forecast →";
    $("archiveLink").hidden=false;
    $("time").setAttribute("aria-label","Native 0.05 second timestep");
  }else {
    state.frame=m.times.length-1;
    const span={region:88,foothills:34,ridge:12,patch:2}[params.get("extent")];
    if(span)state.span=span;
  }
  $("time").max=replay?replay.count-1:state.frame;$("time").disabled=$("play").disabled=m.times.length<2;
  $("height").add(new Option("Auto · zoom","0"));
  for(const ft of m.heightsFt)$("height").add(new Option(ft.toLocaleString()+" ft",ft));
  $("date").textContent=new Date(m.times[0]).toLocaleDateString("en-US",{timeZone:"UTC",month:"long",day:"numeric",year:"numeric"});
  if(replay){
    for(const i of [0,Math.floor((replay.count-1)/2),replay.count-1]){
      const label=document.createElement("span");label.textContent=replay.time(i).slice(0,8);$("ticks").append(label);
    }
  }else for(const [i,t] of m.times.entries()){
    if(m.times.length>8 && i!==0 && i!==m.times.length-1)continue;
    const label=document.createElement("span");label.textContent=fmt(t);$("ticks").append(label);
  }
  const vertical=params.get("vertical");
  if(["1","2.5","5"].includes(vertical)){state.exag=Number(vertical);$("exag").value=vertical;}
  events();refresh();
}
init().catch(fail);
