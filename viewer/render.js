const vertex = `#version 300 es
layout(location=0) in vec3 position;
layout(location=1) in vec2 slope;
layout(location=2) in vec2 chartUv;
layout(location=3) in float field;
uniform vec3 rightAxis, upAxis, toward, focus;
uniform vec2 extent;
uniform vec4 cellUv;
uniform float exaggeration, offsetKm;
out vec3 world;
out vec2 slopeV, uv;
out float value;
void main() {
 world=vec3(position.xy, (position.z+offsetKm)*exaggeration);
 vec3 delta=world-focus;
 gl_Position=vec4(dot(delta,rightAxis)/extent.x,dot(delta,upAxis)/extent.y,-dot(delta,toward)/160.,1.);
 slopeV=slope; uv=cellUv.x>0. ? position.xy*cellUv.xy+cellUv.zw : chartUv; value=field;
}`;
const fragment = `#version 300 es
precision highp float;
in vec3 world;
in vec2 slopeV, uv;
in float value;
uniform float exaggeration, offsetKm, threshold, coverContourKm;
uniform int style, channel, nestMode;
uniform vec4 nestBounds;
uniform bool chartOn, photoOn;
uniform sampler2D chart;
out vec4 color;
void main() {
 vec3 sun=normalize(vec3(-.54,.36,.82));
 vec3 n=normalize(vec3(-slopeV*exaggeration,1.));
 float h=world.z/exaggeration-offsetKm;
 vec3 c;
   vec3 low=mix(vec3(.34,.49,.43),vec3(.53,.62,.42),smoothstep(.01,.30,h));
   vec3 land=mix(low,vec3(.79,.74,.56),smoothstep(.26,1.,h));
   if(chartOn) land=mix(land,texture(chart,uv).rgb,.82);
   float shade=.58+.48*max(dot(n,sun),0.);
   c=land*shade;
   float stepH=.050;
   float line=abs(fract(h/stepH+.5)-.5)/max(fwidth(h/stepH),.001);
   c*=1.-.18*(1.-smoothstep(.25,1.05,line))*smoothstep(.012,.04,h);
   if(photoOn) c=texture(chart,uv).rgb*(.91+.09*max(dot(n,sun),0.));
   if(coverContourKm>0. && chartOn){
     // Grazing illumination and elevation contours reveal model slopes on flat-color maps.
     vec3 light=normalize(vec3(-.74,.56,.37));
     float lighting=clamp(.64+.98*dot(n,light),.47,1.28);
     float interval=h/coverContourKm;
     float delta=max(fwidth(interval),.00001);
     float ink=(1.-smoothstep(.35,1.05,abs(fract(interval+.5)-.5)/delta))
               *(1.-smoothstep(.25,.65,delta));
     c=texture(chart,uv).rgb*lighting*(1.-.23*ink);
   }
   if(style==2){
     vec3 face=normalize(cross(dFdx(world),dFdy(world)));
     if(!gl_FrontFacing)face=-face;
     float lighting=.62+.38*abs(dot(face,sun));
     vec3 roof=photoOn?texture(chart,uv).rgb:vec3(.74,.72,.69);
     c=(abs(face.z)>.55?roof:vec3(.64,.62,.59))*lighting;
   }
   if(style==1){
     vec3 paint=(channel==2)?vec3(.60,.35,.80):value<0.?vec3(.19,.58,.78):vec3(.97,.40,.16);
     float intensity=clamp(abs(value)/threshold,0.,1.);
     c=mix(c,paint*(.76+.25*max(dot(n,sun),0.)),.85*sqrt(intensity));
   }
 if(nestMode!=0){
   vec2 distanceKm=min(world.xy-nestBounds.xy,nestBounds.zw-world.xy);
   if(nestMode==1 && min(distanceKm.x,distanceKm.y)>0.)discard;
   vec2 pixels=distanceKm/max(fwidth(world.xy),vec2(.000001));
   float edge=abs(min(pixels.x,pixels.y));
   if(nestMode==5){
     if(edge>1.4)discard;
     color=vec4(.06,.36,.42,1.);return;
   }
   c=mix(c,vec3(.06,.22,.20),1.-smoothstep(1.3,2.6,edge));
   c=mix(c,vec3(.84,1.,.88),1.-smoothstep(.35,1.4,edge));
   if(nestMode==4)c=vec3(.24,.38,.32);
 }
 color=vec4(c,1.);
}`;

export class Renderer {
  constructor(canvas) {
    this.canvas=canvas;
    // The map redraws on demand; retain its pixels when sidebar and map controls repaint.
    const gl=canvas.getContext("webgl2",{alpha:false,antialias:true,preserveDrawingBuffer:true});
    if(!gl) throw Error("This browser needs WebGL 2 enabled to display the forecast.");
    this.gl=gl;
    const program=gl.createProgram();
    for(const [kind,code] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]) {
      const s=gl.createShader(kind); gl.shaderSource(s,code); gl.compileShader(s);
      if(!gl.getShaderParameter(s,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s));
      gl.attachShader(program,s);
    }
    gl.linkProgram(program);
    if(!gl.getProgramParameter(program,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
    this.program=program;gl.useProgram(program);
    this.u=Object.fromEntries(["rightAxis","upAxis","toward","focus","extent","exaggeration","offsetKm",
      "coverContourKm","cellUv","nestMode","nestBounds","threshold","style","channel","chartOn","photoOn"].map(k=>[k,gl.getUniformLocation(program,k)]));
    gl.enable(gl.DEPTH_TEST); gl.clearColor(.864,.899,.861,1);
    this.blank=this.texture(null);
  }
  texture(image,cellColors=false) {
    const gl=this.gl, t=gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D,t);
    const limit=gl.getParameter(gl.MAX_TEXTURE_SIZE);
    if(image && Math.max(image.width,image.height)>limit){
      const small=document.createElement("canvas"),factor=limit/Math.max(image.width,image.height);
      small.width=Math.round(image.width*factor);small.height=Math.round(image.height*factor);
      small.getContext("2d").drawImage(image,0,0,small.width,small.height);image=small;
    }
    if(image) gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,image);
    else gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,1,1,0,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array([255,255,255,255]));
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,cellColors?gl.NEAREST:gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,cellColors?gl.NEAREST:gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
    return t;
  }
  mesh(data,terrain=false) {
    const gl=this.gl, vao=gl.createVertexArray(), vbo=gl.createBuffer(), ebo=gl.createBuffer();
    gl.bindVertexArray(vao); gl.bindBuffer(gl.ARRAY_BUFFER,vbo);
    gl.bufferData(gl.ARRAY_BUFFER,data.vertices,gl.STATIC_DRAW);
    const attrs=terrain?[[0,3,0],[1,2,3],[2,2,5],[3,1,7]]:[[0,3,0]];
    for(const [id,n,offset] of attrs) {
      gl.enableVertexAttribArray(id); gl.vertexAttribPointer(id,n,gl.FLOAT,false,terrain?32:12,4*offset);
    }
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ebo); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,data.indices,gl.STATIC_DRAW);
    return {vao,vbo,ebo,count:data.indices.length};
  }
  replaySlice(mesh,codes,level,plane){
    // Keep positions, indices and terrain UVs resident; only update the diagnostic.
    const gl=this.gl;
    gl.bindVertexArray(mesh.vao);
    if(!mesh.replayField)mesh.replayField=gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER,mesh.replayField);
    const values=Float32Array.from(codes.subarray(level*plane,(level+1)*plane),v=>v*5);
    gl.bufferData(gl.ARRAY_BUFFER,values,gl.DYNAMIC_DRAW);
    gl.vertexAttribPointer(3,1,gl.FLOAT,false,0,0);
  }
  dispose(mesh) {
    const gl=this.gl; gl.deleteVertexArray(mesh.vao); gl.deleteBuffer(mesh.vbo); gl.deleteBuffer(mesh.ebo);
  }
  begin(cam,volume=null) {
    const gl=this.gl, u=this.u, c=this.canvas, ratio=Math.min(devicePixelRatio,2);
    const w=Math.round(c.clientWidth*ratio),h=Math.round(c.clientHeight*ratio);
    if(c.width!==w || c.height!==h){c.width=w;c.height=h;}
    if(volume)volume.beginTerrain(w,h);
    else gl.bindFramebuffer(gl.FRAMEBUFFER,null);
    gl.useProgram(this.program);
    gl.viewport(0,0,w,h); gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
    for(const k of ["rightAxis","upAxis","toward","focus"]) gl.uniform3fv(u[k],cam[k]);
    gl.uniform2fv(u.extent,cam.extent);gl.uniform1f(u.exaggeration,cam.exag);
  }
  draw(mesh,style,offset=0,texture=null,channel=0,threshold=1,photo=false,nestMode=0,bounds=null,cellUv=null,coverContourKm=0) {
    const gl=this.gl,u=this.u;
    gl.bindVertexArray(mesh.vao);
    gl.uniform1f(u.coverContourKm,coverContourKm);
    gl.uniform4fv(u.cellUv,cellUv||[0,0,0,0]);
    gl.uniform1i(u.nestMode,nestMode);if(bounds)gl.uniform4fv(u.nestBounds,bounds);
    gl.uniform1i(u.style,style);gl.uniform1f(u.offsetKm,offset);
    gl.uniform1i(u.photoOn,photo);gl.uniform1i(u.chartOn,Boolean(texture));gl.bindTexture(gl.TEXTURE_2D,texture||this.blank);
    gl.uniform1i(u.channel,channel);gl.uniform1f(u.threshold,threshold);
    gl.drawElements(gl.TRIANGLES,mesh.count,gl.UNSIGNED_INT,0);
  }
}
