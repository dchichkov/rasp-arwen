// Markers are attached to the current model surface; labels move aside when close together.
export function waypointLayer(canvas,points){
  const ns="http://www.w3.org/2000/svg",layer=document.createElement("div");
  layer.className="waypoints";canvas.parentElement.append(layer);
  const leaders=document.createElementNS(ns,"svg");layer.append(leaders);
  const items=points.map(point=>{
    const dot=document.createElement("i"),label=document.createElement("span"),line=document.createElementNS(ns,"line");
    label.textContent=point.name;label.dataset.waypoint=point.id;dot.className=point.id.endsWith("lz")?"landing":"";
    layer.append(dot,label);leaders.append(line);return {point,dot,label,line};
  });
  const dotProduct=(a,b)=>a.reduce((sum,v,i)=>sum+v*b[i],0);
  return (cam,position)=>{
    const w=canvas.clientWidth,h=canvas.clientHeight,occupied=[];
    for(const {point,dot,label,line} of items){
      const p=position(point),v=p?.map((x,i)=>x-cam.focus[i]);
      const x=v?(1+dotProduct(v,cam.rightAxis)/cam.extent[0])*w/2:-1;
      const y=v?(1-dotProduct(v,cam.upAxis)/cam.extent[1])*h/2:-1;
      const hidden=x<3||x>w-3||y<3||y>h-3;
      dot.hidden=label.hidden=hidden;line.style.display=hidden?"none":"";
      if(hidden)continue;
      dot.style.left=x+"px";dot.style.top=y+"px";
      const lw=label.offsetWidth,lh=label.offsetHeight;
      const left=Math.max(2,Math.min(w-lw-2,x+9));
      const slots=[-lh-4,5,-lh-28,29,-lh-52,53,-lh-76,77];
      const top=slots.map(d=>Math.max(2,Math.min(h-lh-2,y+d))).find(t=>
        occupied.every(r=>left+lw+2<r[0] || left>r[2]+2 || t+lh+2<r[1] || t>r[3]+2))??Math.max(2,y-lh-4);
      label.style.left=left+"px";label.style.top=top+"px";occupied.push([left,top,left+lw,top+lh]);
      for(const [key,val] of Object.entries({x1:x,y1:y,x2:left+3,y2:top+lh/2}))line.setAttribute(key,val);
    }
  };
}
