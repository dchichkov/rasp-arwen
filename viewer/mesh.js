// Coordinates are model kilometres east and north of launch, then km MSL.
export function gridMesh(d) {
  const count = d.nx * d.ny, vertices = new Float32Array(count * 8);
  const indices = new Uint32Array((d.nx - 1) * (d.ny - 1) * 6);
  const h = (x,y) => d.terrain[3*(Math.max(0,Math.min(y,d.ny-1))*d.nx + Math.max(0,Math.min(x,d.nx-1)))];
  let j = 0;
  for (let y=0; y<d.ny; y++) for (let x=0; x<d.nx; x++) {
    const i = y*d.nx+x;
    vertices.set([(x-d.launch[0])*d.dx/1000, (y-d.launch[1])*d.dx/1000, h(x,y)/1000,
      (h(x+1,y)-h(x-1,y))/(2*d.dx), (h(x,y+1)-h(x,y-1))/(2*d.dx),
      d.terrain[3*i+1], d.terrain[3*i+2], 0], 8*i);
    if (x+1<d.nx && y+1<d.ny) {
      indices.set([i,i+1,i+d.nx, i+1,i+d.nx+1,i+d.nx],j); j+=6;
    }
  }
  return {vertices,indices};
}

export function ground(d,x,y) {
  const gx=Math.max(0,Math.min(d.nx-1.00001,x*1000/d.dx+d.launch[0]));
  const gy=Math.max(0,Math.min(d.ny-1.00001,y*1000/d.dx+d.launch[1]));
  const i=Math.floor(gy)*d.nx+Math.floor(gx), fx=gx%1, fy=gy%1, a=d.terrain;
  return ((1-fx)*a[3*i]+fx*a[3*(i+1)])*(1-fy)+((1-fx)*a[3*(i+d.nx)]+fx*a[3*(i+d.nx+1)])*fy;
}

export function footprint(d){
  const k=d.dx/1000;
  return [-d.launch[0]*k,-d.launch[1]*k,(d.nx-1-d.launch[0])*k,(d.ny-1-d.launch[1])*k];
}

export function edgeDistance(bounds,x,y){
  return Math.min(x-bounds[0],y-bounds[1],bounds[2]-x,bounds[3]-y);
}

// Close the vertical seam where the independently modeled surfaces disagree.
export function nestSeam(parent,child){
  const vertices=[],indices=[];
  function add(i,j){
    const x=(i-child.launch[0])*child.dx/1000,y=(j-child.launch[1])*child.dx/1000;
    const gx=x*1000/parent.dx+parent.launch[0],gy=y*1000/parent.dx+parent.launch[1];
    const col=Math.floor(gx),row=Math.floor(gy),fx=gx-col,fy=gy-row;
    const k=row*parent.nx+col,h=offset=>parent.terrain[3*(k+offset)];
    const outer=fx+fy<=1?h(0)*(1-fx-fy)+h(1)*fx+h(parent.nx)*fy:
      h(1)*(1-fy)+h(parent.nx)*(1-fx)+h(parent.nx+1)*(fx+fy-1);
    const v=vertices.length/3;
    vertices.push(x,y,outer/1000,x,y,child.terrain[3*(j*child.nx+i)]/1000);
    if(v)indices.push(v-2,v-1,v,v-1,v+1,v);
  }
  for(let i=0;i<child.nx;i++)add(i,0);
  for(let j=1;j<child.ny;j++)add(child.nx-1,j);
  for(let i=child.nx-2;i>=0;i--)add(i,child.ny-1);
  for(let j=child.ny-2;j>=0;j--)add(0,j);
  return {vertices:new Float32Array(vertices),indices:new Uint32Array(indices)};
}

// Lidar supplies heights above local ground. Put every roof on the same triangulated
// WRF HGT surface that the renderer draws, including on locally sloping cells.
export function buildingMesh(buffer,d){
  if(buffer.byteLength<8)throw Error("Incomplete lidar geometry");
  const [nv,ni]=new Uint32Array(buffer,0,2);
  if(!nv || ni%3 || buffer.byteLength!==8+12*nv+4*ni)throw Error("Invalid lidar geometry");
  const positions=new Float32Array(buffer,8,3*nv), vertices=new Float32Array(8*nv);
  const indices=new Uint32Array(buffer,8+12*nv,ni);
  for(const index of indices)if(index>=nv)throw Error("Invalid lidar triangle");
  for(let v=0;v<nv;v++){
    const x=positions[3*v]/1000,y=positions[3*v+1]/1000,agl=positions[3*v+2];
    const gx=Math.max(0,Math.min(d.nx-1.00001,x*1000/d.dx+d.launch[0]));
    const gy=Math.max(0,Math.min(d.ny-1.00001,y*1000/d.dx+d.launch[1]));
    const i=(Math.floor(gy)*d.nx+Math.floor(gx))*3,fx=gx%1,fy=gy%1;
    const sample=k=>fx+fy<=1?d.terrain[i+k]*(1-fx-fy)+fx*d.terrain[i+3+k]+fy*d.terrain[i+3*d.nx+k]:
      d.terrain[i+3+k]*(1-fy)+d.terrain[i+3*d.nx+k]*(1-fx)+d.terrain[i+3*(d.nx+1)+k]*(fx+fy-1);
    vertices.set([x,y,(sample(0)+agl)/1000,0,0,sample(1),sample(2),0],8*v);
  }
  return {vertices,indices};
}
