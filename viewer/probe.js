import {edgeDistance,ground} from "./mesh.js";

// Follow the orthographic view ray from above the domain to its first terrain crossing.
export function pickGround(d,cam,nx,ny,child=null){
  const origin=cam.focus.map((v,i)=>v+nx*cam.extent[0]*cam.rightAxis[i]+ny*cam.extent[1]*cam.upAxis[i]);
  const r=cam.toward;
  const point=t=>origin.map((v,i)=>v+t*r[i]);
  const inside=([x,y])=>{
    const i=x*1000/d.dx+d.launch[0],j=y*1000/d.dx+d.launch[1];
    return i>=0 && i<=d.nx-1 && j>=0 && j<=d.ny-1;
  };
  const domainAt=(x,y)=>child && edgeDistance(child.bounds,x,y)>=0?child:d;
  const above=([x,y,z])=>z-ground(domainAt(x,y),x,y)*cam.exag/1000;
  const step=(child||d).dx/2500, end=(Math.min(d.minZ,child?.minZ??d.minZ)*cam.exag-.01-origin[2])/r[2];
  let last=null;
  for(let t=(Math.max(d.maxZ,child?.maxZ??d.maxZ)*cam.exag+.01-origin[2])/r[2];t>=end-step;t-=step){
    const p=point(t);
    if(!inside(p)){last=null;continue;}
    if(last!==null && above(p)<=0){
      let a=t,b=last;
      for(let i=0;i<10;i++){const mid=(a+b)/2;if(above(point(mid))>0)b=mid;else a=mid;}
      const hit=point((a+b)/2);
      const domain=domainAt(hit[0],hit[1]);
      return {domain,ij:[Math.round(hit[0]*1000/domain.dx+domain.launch[0]),Math.round(hit[1]*1000/domain.dx+domain.launch[1])]};
    }
    last=t;
  }
  return null;
}
export function updateProbe(d,ij,values,levels,field,wind,packed=false){
  const box=document.getElementById("profile");
  box.hidden=!ij || !values;
  if(box.hidden)return;
  document.querySelector("#profile strong").textContent=d.dx.toLocaleString()+" m grid profile";
  const [i,j]=ij, cell=d.nx*j+i;
  document.getElementById("elev").textContent="Terrain "+Math.round(d.terrain[3*cell]/.3048).toLocaleString()+" ft MSL";
  document.getElementById("wind").hidden=!wind;
  if(wind){
    const east=wind[2*cell],north=wind[2*cell+1],speed=Math.hypot(east,north);
    const from=(Math.round(Math.atan2(-east,-north)*180/Math.PI)+360)%360;
    document.getElementById("wind").textContent="10 m wind · "+speed.toFixed(1)+" kt"+(speed>=.5?" from "+String(from||360).padStart(3,"0")+"° true":"");
  }
  document.getElementById("profileField").textContent=["Vertical wind","Warm lift","Wind variability"][field]+" · ft/min";
  const rows=document.getElementById("profileRows");rows.replaceChildren();
  const entries=[300,200,150,100,75,50].map(ft=>[ft,packed?5*values[levels.indexOf(ft)*d.nx*d.ny+cell]:values[3*(levels.indexOf(ft)*d.nx*d.ny+cell)+field]]);
  const max=Math.max(100,...entries.map(([,v])=>Math.abs(v)));
  for(const [ft,val] of entries){
    const row=document.createElement("div"),h=document.createElement("span"),track=document.createElement("i"),fill=document.createElement("b"),read=document.createElement("span");
    h.textContent=ft+"′";read.textContent=val>0?"+"+val:val;
    fill.style.width=50*Math.abs(val)/max+"%";fill.style.left=val>=0?"50%":50-50*Math.abs(val)/max+"%";
    fill.style.background=field===2?"#9e6cbb":val>=0?"#d16c3c":"#438bb4";
    track.append(fill);row.append(h,track,read);rows.append(row);
  }
}
