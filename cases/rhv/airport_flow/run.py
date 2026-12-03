"""One-way ArWen-driven, isothermal 1 m D3Q19 airflow over RHV lidar solids."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import time

import cupy as cp
import numpy as np

LEVELS=(2,5,10,20)


def simulate(source,out,duration,crop,bare_only=False):
    provenance=json.loads(source.with_suffix('.sources.json').read_text())
    source_hash=sha256(source.read_bytes()).hexdigest()
    if provenance['inputSha256']!=source_hash:raise ValueError('Parent receipt differs from the airflow input')
    with np.load(source) as data:
        bare=data['bare'].copy();solid=data['solid'].copy()
        ox,oy,zbase=map(int,data['origin'])
        winds=data['wind'];times=data['times'].tolist();affine=data['affine'].tolist()
    if bare_only:solid=bare.copy()
    if crop:
        x,y,size=crop
        if min(x,y)<0 or max(x+size,y+size)>bare.shape[0]:raise ValueError('Invalid smoke crop')
        bare=np.ascontiguousarray(bare[y:y+size,x:x+size]);solid=np.ascontiguousarray(solid[y:y+size,x:x+size])
        ox+=x;oy+=y
    ny,nx=bare.shape;nz=winds.shape[1];n=nx*ny*nz
    from datetime import datetime
    interval=(datetime.strptime(times[1],'%Y-%m-%d_%H_%M_%S')-datetime.strptime(times[0],'%Y-%m-%d_%H_%M_%S')).total_seconds()
    if not 0<duration<=interval:raise ValueError('Requested period exceeds parent forcing')
    speed=np.linalg.norm(winds[:,:,(oy//10):((oy+ny)//10+1),(ox//10):((ox+nx)//10+1),:3],axis=-1).max()
    hz=max(40,int(np.ceil(float(speed)/.095)))
    dt=1/hz
    free,total=cp.cuda.runtime.memGetInfo();required=2*19*4*n+winds.nbytes+nx*ny*20
    if free < required+512*2**20:raise MemoryError(f'{required/2**30:.2f} GiB arrays, {free/2**30:.2f} GiB available')
    out.mkdir(parents=True,exist_ok=True)
    if (out/'manifest.json').exists():raise FileExistsError(f'Completed simulation exists in {out}')
    print(f'{nx}x{ny}x{nz}, {required/2**30:.2f} GiB, {free/2**30:.2f} GiB free, {hz} steps/s, parent peak {speed:.2f} m/s',flush=True)
    if bare.dtype!=solid.dtype or bare.dtype not in (np.dtype('u1'),np.dtype('<u2')):
        raise ValueError('Unsupported voxel height type')
    compile_options=('--std=c++11','-DTALL_TERRAIN') if bare.itemsize==2 else ('--std=c++11',)
    module=cp.RawModule(code=Path(__file__).with_name('flow.cu').read_text(),options=compile_options)
    init,step,sample=[module.get_function(k) for k in ('initialize','step','sample')]
    f,g=(cp.empty((19,n),dtype='f4') for _ in range(2))
    a,b=(cp.asarray(p) for p in winds);del winds
    ground,obstacles=cp.asarray(bare),cp.asarray(solid)
    windout=cp.empty((ny,nx,4),dtype='f4')
    dims=tuple(map(np.int32,(nx,ny,nz)));offsets=tuple(map(np.int32,(ox,oy)));dt32=np.float32(dt)
    block=(128,);grid=((n+127)//128,);plane=((nx*ny+127)//128,)
    init(grid,block,(f,obstacles,a,b,*dims,*offsets,dt32))
    step_count=round(duration*hz);every=min(5*hz,step_count)
    states=[];start=time.perf_counter()
    for it in range(step_count+1):
        if it%every==0 or it==step_count:
            ranges=[]
            for level in LEVELS:
                sample(plane,block,(f,ground,obstacles,windout,*dims,dt32,np.int32(level)))
                u=windout.get()
                valid=(bare.astype('i2')+level>=solid)&(bare.astype('i2')+level<nz)
                if not np.isfinite(u).all() or np.any((u[:,:,3][valid]<.90)|(u[:,:,3][valid]>1.10)):
                    raise FloatingPointError(f'Invalid LBM state at step {it}')
                if np.any(u[~valid]!=0):raise ValueError('Wind inside a solid')
                if abs(u[:,:,:3]).max()>320:raise FloatingPointError('Velocity overflow')
                vel=np.rint(u[:,:,:3]*100).astype('<i2')
                with gzip.open(out/f't{it}-h{level}.bin.gz','wb',compresslevel=1) as gz:gz.write(vel.tobytes())
                ranges.append((float(np.linalg.norm(u[valid,:3],axis=-1).max()),float(u[:,:,3][valid].min()),float(u[:,:,3][valid].max())))
            states.append({'step':it,'seconds':it*dt,'ranges':ranges})
            print(f'{it}/{step_count} steps, {time.perf_counter()-start:.1f} wall s, peak wind {max(r[0] for r in ranges):.2f} m/s',flush=True)
        if it<step_count:
            step(grid,block,(f,g,obstacles,a,b,*dims,*offsets,dt32,np.float32((it+.5)*dt/interval),np.float32(.5+3*.04*dt)))
            f,g=g,f
    with gzip.open(out/'surface.bin.gz','wb',compresslevel=4) as gz:gz.write(np.stack((bare,solid),axis=-1).tobytes())
    manifest=dict(surfaceBytes=bare.itemsize,shape=[nx,ny,nz],dx=1,origin=[ox,oy,zbase],affine=affine,levels=list(LEVELS),timeStep=dt,
                  parentTimes=times,states=states,wallSeconds=time.perf_counter()-start,arrayGiB=required/2**30,
                  sourceHash=source_hash,parentRun=provenance['parentRun'],parentHistories=provenance['histories'],buildingColumns=int(np.sum(solid>bare)),
                  closure='Regularized D3Q19 with Smagorinsky Cs=0.16, viscosity floor 0.04 m²/s',isothermal=True)
    tmp=out/'manifest.tmp';tmp.write_text(json.dumps(manifest,indent=2)+'\n');tmp.replace(out/'manifest.json')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('out',type=Path)
    p.add_argument('--seconds',type=int,default=60);p.add_argument('--crop',type=int,nargs=3)
    p.add_argument('--bare',action='store_true')
    args=p.parse_args();simulate(args.source,args.out,args.seconds,args.crop,args.bare)
