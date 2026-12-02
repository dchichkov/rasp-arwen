// Request only the sampled frame, including at accelerated speeds. A simple
// server may return the complete archive instead; share that initial request.
let index, file, whole, probe;
async function readChunk(i){
  const [offset,length]=index.chunks[i];
  if(!whole){
    const end=offset+length-1;
    const response=await fetch(file,{headers:{Range:`bytes=${offset}-${end}`}});
    if(!response.ok)throw Error("Unable to read replay NetCDF ("+response.status+")");
    if(response.status===206){
      if(response.headers.get("Content-Range")!==`bytes ${offset}-${end}/${index.bytes}`)
        throw Error("Incorrect NetCDF byte range");
      const bytes=await response.arrayBuffer();
      if(bytes.byteLength!==length)throw Error("Incomplete NetCDF frame");
      return new Uint8Array(bytes);
    }
    const bytes=await response.arrayBuffer();
    if(bytes.byteLength!==index.bytes)throw Error("Incomplete replay NetCDF");
    whole=bytes;
  }
  return new Uint8Array(whole,offset,length);
}
async function frame(i){
  if(!probe)probe={i,bytes:readChunk(i).catch(error=>{probe=null;throw error;})};
  const first=await probe.bytes;
  const compressed=i===probe.i?first:await readChunk(i);
  const stream=new Blob([compressed]).stream().pipeThrough(new DecompressionStream("deflate"));
  const raw=await new Response(stream).arrayBuffer();
  if(raw.byteLength!==index.shape.reduce((a,b)=>a*b,index.width))throw Error("Incorrect NetCDF frame length");
  if(index.shuffle && index.width===2){
    const bytes=new Uint8Array(raw), n=bytes.length/2, words=new Uint16Array(n);
    for(let j=0;j<n;j++)words[j]=bytes[j]|(bytes[n+j]<<8);
    return words.buffer;
  }
  return raw;
}
self.onmessage=async({data})=>{
  if(data.index){index=data.index; file=data.file;return;}
  try{
    const buffer=await frame(data.i);self.postMessage({i:data.i,buffer},[buffer]);
  }catch(e){self.postMessage({i:data.i,error:String(e.message||e)});}
};
