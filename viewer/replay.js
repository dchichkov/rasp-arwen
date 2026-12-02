export class NativeReplay {
  constructor(index,url){
    this.index=index;
    this.start=Date.parse(index.start);
    if(index.scale!==5 || ![1,2].includes(index.width) || index.stepMs!==50 ||
       index.shape.length!==3 || !index.shape.every(n=>Number.isSafeInteger(n) && n>0) || !index.chunks.length || !Number.isFinite(this.start))
      throw Error("Unsupported native replay index");
    this.cache=new Map();
    this.pending=new Map();
    this.worker=new Worker(new URL("./replay-worker.js",import.meta.url),{type:"module"});
    this.worker.onmessage=({data})=>{
      const job=this.pending.get(data.i);
      if(!job)return;
      this.pending.delete(data.i);
      if(data.error){job.reject(Error(data.error));return;}
      const CodeArray=index.signed
        ? (index.width===1?Int8Array:Int16Array)
        : (index.width===1?Uint8Array:Uint16Array);
      const codes=new CodeArray(data.buffer);
      this.cache.set(data.i,codes);
      if(this.cache.size>8)this.cache.delete(this.cache.keys().next().value);
      job.resolve(codes);
    };
    this.worker.onerror=event=>{
      this.error=Error(event.message||"Replay decoder failed");
      for(const job of this.pending.values())job.reject(this.error);
      this.pending.clear();
    };
    this.worker.postMessage({index,file:new URL(index.file,url).href});
  }
  close(){
    this.worker.terminate();
    this.error=Error("Replay field changed");
    for(const job of this.pending.values())job.reject(this.error);
    this.pending.clear();this.cache.clear();
  }
  get count(){return this.index.chunks.length;}
  time(i){return new Date(this.start+i*this.index.stepMs).toISOString().slice(11,23);}
  frame(i){
    if(this.error)return Promise.reject(this.error);
    if(this.cache.has(i))return Promise.resolve(this.cache.get(i));
    if(this.pending.has(i))return this.pending.get(i).promise;
    const job={};
    job.promise=new Promise((resolve,reject)=>Object.assign(job,{resolve,reject}));
    this.pending.set(i,job);this.worker.postMessage({i});return job.promise;
  }
}
