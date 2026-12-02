// Render the peak visible magnitude through the terrain-following forecast volume.
export const PALETTES=[
  [[1,.80,.54],[.82,.26,.035]],
  [[.70,.87,.98],[.075,.34,.69]],
  [[.85,.75,.95],[.48,.24,.70]]
];
export const colorWeight=value=>Math.abs(value)/(Math.abs(value)+220);
export function shade(palette,value){
  const t=colorWeight(value),[lo,hi]=PALETTES[palette];
  return "rgb("+lo.map((v,i)=>Math.round(255*(v+(hi[i]-v)*t))).join(",")+")";
}

const vertex=`#version 300 es
void main(){
  vec2 p=vec2((gl_VertexID<<1)&2, gl_VertexID&2);
  gl_Position=vec4(p*2.-1.,0.,1.);
}`;
const fragment=`#version 300 es
precision highp float;
precision highp sampler2DArray;
precision highp sampler2D;
uniform sampler2D terrainColor,terrainDepth,elevation,childElevation;
uniform sampler2DArray wind,childWind;
uniform bool nested;
uniform vec2 childLaunch;
uniform vec3 childMin,childMax;
uniform float childDx,childSlope;
uniform vec2 viewport,extent,launch;
uniform vec3 rightAxis,upAxis,toward,focus,boxMin,boxMax;
uniform float dx,exag,threshold,maxSlope,fieldScale,levels[32];
uniform int top,channel;
out vec4 color;

int lowerLevel(float agl){
  int lo=0,hi=top;
  for(int j=0;j<5;j++){
    int mid=(lo+hi)/2;
    if(agl>=levels[mid])lo=mid;else hi=mid;
  }
  return min(lo,top-1);
}
float fieldAt(sampler2DArray field,vec2 uv,int lo,float fraction){
  return fieldScale*mix(texture(field,vec3(uv,float(lo))).r,
             texture(field,vec3(uv,float(lo+1))).r,fraction);
}
void traceGrid(sampler2DArray field,sampler2D heights,vec2 anchor,float spacing,float slopeBound,
               vec3 boxMin,vec3 boxMax,vec3 origin,vec3 ray,vec3 safeRay,vec2 interval,
               inout float best,inout vec3 result,vec3 base){
  vec3 t0=(boxMin-origin)/safeRay,t1=(boxMax-origin)/safeRay;
  vec3 entry=min(t0,t1),exitPos=max(t0,t1);
  float start=max(max(entry.x,entry.y),entry.z);
  float end=min(min(exitPos.x,exitPos.y),exitPos.z);
  start=max(start,interval.x);end=min(end,interval.y);
  if(end<=start)return;
  vec3 dims=vec3(textureSize(field,0));
  float horizontal=length(ray.xy);
  float maxAglRate=abs(ray.z)+horizontal*slopeBound;
  float gridStep=spacing*.50/max(horizontal,.000001);
  float peak=0., insideKm=0.;
  float front=start, prevT=start, prevSpeed=0.;
  float t=start;
  // The ray advances at most half a horizontal cell or half a vertical layer
  // per sample inside the field. Empty space can be skipped using the maximum
  // ground gradient. top indexes the selected upper AGL level, inclusive.
  while(t<=end){
    vec3 p=origin+t*ray;
    vec2 uv=(p.xy/spacing+anchor+.5)/dims.xy;
    float agl=p.z-texture(heights,uv).r;
    float outside=max(levels[0]-agl,agl-levels[top]);
    float stepSize,speedHere=0.;
    if(outside>0.){
      stepSize=max(min(gridStep,(levels[1]-levels[0])*.5/maxAglRate),outside/maxAglRate);
    }else{
      int lo=lowerLevel(agl);
      float dz=levels[lo+1]-levels[lo];
      float fraction=(agl-levels[lo])/dz;
      float sampleValue=fieldAt(field,uv,lo,fraction);
      speedHere=abs(sampleValue);
      if(speedHere>abs(peak))peak=sampleValue;
      stepSize=min(gridStep,.5*dz/maxAglRate);
    }
    // Estimate threshold crossings between samples. Thickness softens the
    // silhouette; the shade itself is still set by the strongest sample.
    if(speedHere>=threshold){
      float from=prevSpeed>=threshold?prevT:mix(prevT,t,(threshold-prevSpeed)/(speedHere-prevSpeed));
      insideKm+=t-from;front=t;
    }else if(prevSpeed>=threshold){
      front=mix(prevT,t,(prevSpeed-threshold)/(prevSpeed-speedHere));
      insideKm+=front-prevT;
    }
    prevSpeed=speedHere;prevT=t;
    if(t==end)break;
    t=min(end,t+max(.00001,stepSize));
  }
  float speed=abs(peak);
  if(speed<threshold || speed<=best)return;
  best=speed;
  // Shade the visible front with the model-field gradient. At the selected
  // height limits the exposed face follows the terrain, even in a uniform field.
  vec3 frontPoint=origin+front*ray;
  vec2 uv=(frontPoint.xy/spacing+anchor+.5)/dims.xy;
  vec2 ex=vec2(1./dims.x,0.),ey=vec2(0.,1./dims.y);
  float agl=clamp(frontPoint.z-texture(heights,uv).r,levels[0],levels[top]);
  int lo=lowerLevel(agl);
  float dz=levels[lo+1]-levels[lo],f=(agl-levels[lo])/dz;
  vec2 slope=vec2(texture(heights,uv+ex).r-texture(heights,uv-ex).r,
                  texture(heights,uv+ey).r-texture(heights,uv-ey).r)/(2.*spacing);
  vec2 grad=vec2(fieldAt(field,uv+ex,lo,f)-fieldAt(field,uv-ex,lo,f),
                 fieldAt(field,uv+ey,lo,f)-fieldAt(field,uv-ey,lo,f))/(2.*spacing);
  float vertical=(fieldAt(field,uv,lo,1.)-fieldAt(field,uv,lo,0.))/dz;
  vec3 normal=vec3(grad-vertical*slope,vertical/exag);
  normal/=max(length(normal),.00001);
  if(dot(normal,toward)<0.)normal=-normal;
  vec3 cap=normalize(vec3(-slope*exag,1.));
  float edge=min(agl-levels[0],levels[top]-agl);
  normal=mix(cap,normal,smoothstep(0.,.30*dz,edge));
  float weight=speed/(speed+220.);
  vec3 lightColor=channel==2?vec3(${PALETTES[2][0]}):peak<0.?vec3(${PALETTES[1][0]}):vec3(${PALETTES[0][0]});
  vec3 deepColor=channel==2?vec3(${PALETTES[2][1]}):peak<0.?vec3(${PALETTES[1][1]}):vec3(${PALETTES[0][1]});
  float light=.90+.12*max(dot(normal,normalize(vec3(-.54,.36,.82))),0.);
  float body=1.-exp(-insideKm*length(ray)/max(.020,spacing));
  result=mix(base,mix(lightColor,deepColor,weight)*light,.33+.27*body+.28*weight);
}
void main(){
  vec2 screen=gl_FragCoord.xy/viewport;
  vec3 base=texture(terrainColor,screen).rgb;
  color=vec4(base,1.);
  // Ray coordinates use km MSL with true vertical scale. The opaque terrain
  // depth gives the exact visible endpoint, including occlusion by nearer ridges.
  vec2 offset=(2.*screen-1.)*extent;
  vec3 origin=focus+offset.x*rightAxis+offset.y*upAxis;
  vec3 ray=toward; origin.z/=exag; ray.z/=exag;
  vec3 safeRay=mix(ray,vec3(1.e-9),lessThan(abs(ray),vec3(1.e-9)));
  float farT=(.5-texture(terrainDepth,screen).r)*320., nearT=160.;
  float best=0.;
  vec3 result=base;
  // Split at the two vertical sides the ray crosses. The child owns the whole
  // air column inside its footprint; the parent owns both exterior segments.
  vec2 a=(childMin.xy-origin.xy)/safeRay.xy,b=(childMax.xy-origin.xy)/safeRay.xy;
  vec2 enter=min(a,b),leave=max(a,b);
  float first=max(farT,max(enter.x,enter.y)),last=min(nearT,min(leave.x,leave.y));
  if(!nested || first>=last){
    traceGrid(wind,elevation,launch,dx,maxSlope,boxMin,boxMax,origin,ray,safeRay,vec2(farT,nearT),best,result,base);
  }else{
    for(int side=0;side<2;side++){
      vec2 interval=side==0?vec2(farT,first):vec2(last,nearT);
      traceGrid(wind,elevation,launch,dx,maxSlope,boxMin,boxMax,origin,ray,safeRay,interval,best,result,base);
    }
    traceGrid(childWind,childElevation,childLaunch,childDx,childSlope,childMin,childMax,
              origin,ray,safeRay,vec2(first,last),best,result,base);
  }
  color=vec4(result,1.);
}`;

export class VolumeRenderer {
  constructor(gl){
    this.gl=gl;
    this.program=gl.createProgram();
    for(const [type,src] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]){
      const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);
      if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));
      gl.attachShader(this.program,s);gl.deleteShader(s);
    }
    gl.linkProgram(this.program);
    if(!gl.getProgramParameter(this.program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(this.program));
    this.u=Object.fromEntries(["fieldScale","terrainColor","terrainDepth","elevation","wind","nested","childWind","childElevation","childLaunch","childMin","childMax","childDx","childSlope","viewport","extent","launch",
      "rightAxis","upAxis","toward","focus","boxMin","boxMax","dx","exag","threshold","maxSlope","levels","top","channel"
    ].map(k=>[k,gl.getUniformLocation(this.program,k)]));
    this.primary=new VolumeGrid(this);this.child=new VolumeGrid(this);
    this.fbo=gl.createFramebuffer();this.vao=gl.createVertexArray();
  }
  texture(target,filter){
    const gl=this.gl,t=gl.createTexture();gl.bindTexture(target,t);
    for(const k of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])gl.texParameteri(target,k,filter);
    for(const k of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(target,k,gl.CLAMP_TO_EDGE);
    if(target===gl.TEXTURE_2D_ARRAY)gl.texParameteri(target,gl.TEXTURE_WRAP_R,gl.CLAMP_TO_EDGE);
    return t;
  }
  beginTerrain(width,height){
    const gl=this.gl;gl.bindFramebuffer(gl.FRAMEBUFFER,this.fbo);
    if(width===this.width && height===this.height)return;
    this.width=width;this.height=height;
    const attachment=(old,format,type,internal,slot)=>{
      if(old)gl.deleteTexture(old);
      const t=this.texture(gl.TEXTURE_2D,gl.NEAREST);
      gl.texImage2D(gl.TEXTURE_2D,0,internal,width,height,0,format,type,null);
      gl.framebufferTexture2D(gl.FRAMEBUFFER,slot,gl.TEXTURE_2D,t,0);return t;
    };
    this.color=attachment(this.color,gl.RGBA,gl.UNSIGNED_BYTE,gl.RGBA8,gl.COLOR_ATTACHMENT0);
    this.depth=attachment(this.depth,gl.DEPTH_COMPONENT,gl.UNSIGNED_INT,gl.DEPTH_COMPONENT24,gl.DEPTH_ATTACHMENT);
    if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE)throw Error("Volume framebuffer is incomplete");
  }
  prepare(d,values,channel,heights,child=null){
    this.fieldScale=1;
    this.primary.prepare(d,values,channel,heights);
    this.nested=Boolean(child);
    if(child)this.child.prepare(child.domain,child.values,channel,heights);
    this.maxByLevel=this.primary.maxByLevel.map((v,i)=>child?Math.max(v,this.child.maxByLevel[i]):v);
  }
  prepareReplay(d,codes,heights,channel){
    this.nested=false;
    const grid=this.primary,gl=this.gl;
    grid.geometry(d,heights);
    if(grid.values===codes && grid.channel===channel)return;
    grid.values=codes;grid.channel=channel;
    // Signed wind must interpolate through zero. Upload integer codes as floats
    // and apply the NetCDF scale after interpolation. Turbulence bytes can use R8.
    const normalized=codes instanceof Uint8Array;
    const format=normalized?gl.R8:gl.R16F;
    this.fieldScale=normalized?255*5:5;
    if(grid.replayFormat!==format){
      if(grid.wind)gl.deleteTexture(grid.wind);
      grid.wind=this.texture(gl.TEXTURE_2D_ARRAY,gl.LINEAR);
      gl.texStorage3D(gl.TEXTURE_2D_ARRAY,1,format,d.nx,d.ny,heights.length);
      grid.replayFormat=format;
    }else gl.bindTexture(gl.TEXTURE_2D_ARRAY,grid.wind);
    let data=codes;
    if(!normalized){
      if(grid.upload?.length!==codes.length)grid.upload=new Float32Array(codes.length);
      grid.upload.set(codes);data=grid.upload;
    }
    gl.texSubImage3D(gl.TEXTURE_2D_ARRAY,0,0,0,0,d.nx,d.ny,heights.length,gl.RED,
      normalized?gl.UNSIGNED_BYTE:gl.FLOAT,data);
  }
  draw(cam,top,threshold){
    const gl=this.gl,u=this.u,grid=this.primary,d=grid.domain,dx=d.dx/1000;
    const child=this.nested?this.child:grid,c=child.domain,cdx=c.dx/1000;
    gl.bindFramebuffer(gl.FRAMEBUFFER,null);gl.disable(gl.DEPTH_TEST);gl.useProgram(this.program);
    for(const [unit,name,texture] of [[0,"terrainColor",this.color],[1,"terrainDepth",this.depth],
      [2,"elevation",grid.elevation],[3,"wind",grid.wind],[4,"childElevation",child.elevation],[5,"childWind",child.wind]]){
      gl.activeTexture(gl.TEXTURE0+unit);gl.bindTexture(unit===3 || unit===5?gl.TEXTURE_2D_ARRAY:gl.TEXTURE_2D,texture);gl.uniform1i(u[name],unit);
    }
    gl.uniform2f(u.viewport,this.width,this.height);gl.uniform2fv(u.extent,cam.extent);gl.uniform2fv(u.launch,d.launch);
    for(const k of ["rightAxis","upAxis","toward","focus"])gl.uniform3fv(u[k],cam[k]);
    gl.uniform3f(u.boxMin,-d.launch[0]*dx,-d.launch[1]*dx,d.minZ+grid.levels[0]-.001);
    gl.uniform3f(u.boxMax,(d.nx-1-d.launch[0])*dx,(d.ny-1-d.launch[1])*dx,d.maxZ+grid.levels[top]+.001);
    gl.uniform1f(u.fieldScale,this.fieldScale);gl.uniform1i(u.nested,this.nested);gl.uniform2fv(u.childLaunch,c.launch);
    gl.uniform1f(u.childDx,cdx);gl.uniform1f(u.childSlope,child.maxSlope);
    gl.uniform3f(u.childMin,-c.launch[0]*cdx,-c.launch[1]*cdx,c.minZ+grid.levels[0]-.001);
    gl.uniform3f(u.childMax,(c.nx-1-c.launch[0])*cdx,(c.ny-1-c.launch[1])*cdx,c.maxZ+grid.levels[top]+.001);
    gl.uniform1fv(u.levels,grid.levels);gl.uniform1f(u.dx,dx);gl.uniform1f(u.exag,cam.exag);
    gl.uniform1f(u.threshold,threshold);gl.uniform1f(u.maxSlope,grid.maxSlope);gl.uniform1i(u.top,top);gl.uniform1i(u.channel,grid.channel);
    gl.bindVertexArray(this.vao);gl.drawArrays(gl.TRIANGLES,0,3);
    gl.activeTexture(gl.TEXTURE0);gl.enable(gl.DEPTH_TEST);
  }
}

class VolumeGrid {
  constructor(renderer){this.renderer=renderer;this.gl=renderer.gl;}
  geometry(d,heights){
    const gl=this.gl,plane=d.nx*d.ny;
    if(heights.length<2 || heights.length>32)throw Error("Volume needs 2–32 ordered AGL heights");
    if(this.domain!==d){
      if(this.elevation)gl.deleteTexture(this.elevation);
      const h=new Float32Array(plane);let maxX=0,maxY=0;
      for(let i=0;i<plane;i++){
        h[i]=d.terrain[3*i]/1000;
        if(i%d.nx)maxX=Math.max(maxX,Math.abs(h[i]-h[i-1]));
        if(i>=d.nx)maxY=Math.max(maxY,Math.abs(h[i]-h[i-d.nx]));
      }
      this.maxSlope=Math.hypot(maxX,maxY)/(d.dx/1000);
      this.elevation=this.renderer.texture(gl.TEXTURE_2D,gl.LINEAR);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.R16F,d.nx,d.ny,0,gl.RED,gl.FLOAT,h);
      this.domain=d;this.values=null;
      this.levels=Float32Array.from(heights,h=>h*.0003048);
    }
  }
  prepare(d,values,channel,heights){
    const gl=this.gl,plane=d.nx*d.ny;
    this.geometry(d,heights);
    if(this.values===values && this.channel===channel)return;
    this.values=values;this.channel=channel;
    const data=new Float32Array(plane*heights.length);
    this.maxByLevel=[];
    for(let z=0;z<heights.length;z++){
      let max=0;
      for(let i=z*plane;i<(z+1)*plane;i++){
        data[i]=values[3*i+channel];max=Math.max(max,Math.abs(data[i]));
      }
      this.maxByLevel.push(max);
    }
    if(this.wind)gl.deleteTexture(this.wind);
    this.wind=this.renderer.texture(gl.TEXTURE_2D_ARRAY,gl.LINEAR);
    gl.texImage3D(gl.TEXTURE_2D_ARRAY,0,gl.R16F,d.nx,d.ny,heights.length,0,gl.RED,gl.FLOAT,data);
  }
}
