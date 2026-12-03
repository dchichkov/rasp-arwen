"""Voxelize the surveyed RHV airfield and interpolate ArWen wind onto fixed MSL levels."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from netCDF4 import Dataset
import numpy as np
from scipy import ndimage


def prepare(history, lidar, output, size=1536, layers=80, center=(1500,1500),terrain_relative=False):
    x0,y0=(int(v)-size//2 for v in center)
    with np.load(lidar) as src:
        box=np.s_[y0:y0+size,x0:x0+size]
        ground=src['terrain'][box]
        roof=src['roofs'][box]
        affine=src['affine']
        reference_ground=src['terrain'].reshape(300,10,300,10).mean(axis=(1,3)) if terrain_relative else None
    if ground.shape!=(size,size):raise ValueError('Grid exceeds the surveyed terrain')
    # Class-6 returns can have one-metre sampling holes. Use the footprint and
    # median roof height within each connected building, as in the roof inspector.
    mask=ndimage.binary_closing(roof>1.5,structure=np.ones((3,3)))
    labels,n=ndimage.label(mask)
    areas=np.bincount(labels.ravel(),minlength=n+1)
    heights=np.zeros(n+1)
    retained=np.flatnonzero(areas>=20)
    retained=retained[retained!=0]
    if retained.size:
        heights[retained]=ndimage.median(roof,np.where(roof>1.5,labels,0),retained)
    buildings=heights[labels]
    base=int(np.floor(ground.min()))-1
    top=np.rint(ground+buildings-base)
    dtype='u1' if top.max()<=255 else '<u2'
    bare=np.rint(ground-base).astype(dtype)
    solid=top.astype(dtype)
    if int(solid.max())+8>=layers:raise ValueError('Insufficient free air above obstacles')
    run_names={p.parents[3].name for p in history}
    if len(run_names)!=1:raise ValueError("Pass consecutive histories from one ArWen run")
    times=[]
    profiles=[]
    for file in history:
        with Dataset(file) as d:
            lon,lat=(np.asarray(d[k][0]) for k in ('XLONG','XLAT'))
            if lon.shape!=(300,300) or d.DX!=10:raise ValueError('Expected a 300 × 300, 10 m ArWen parent')
            levels=24 if terrain_relative else 11
            z=(np.asarray(d['PH'][0,:levels+1])+np.asarray(d['PHB'][0,:levels+1]))/9.81
            ground10=np.asarray(d['HGT'][0])
            zm=.5*(z[1:]+z[:-1])
            u=np.array(d['U'][0,:levels]);v=np.array(d['V'][0,:levels]);w=np.asarray(d['W'][0,:levels+1])
            components=[.5*(u[:,:,1:]+u[:,:,:-1]),.5*(v[:,1:]+v[:,:-1]),.5*(w[1:]+w[:-1])]
            p=np.zeros((layers,300,300,4),'f4')
            for k in range(layers):
                h=base+k+.5
                if terrain_relative:h=h+ground10-reference_ground
                upper=np.sum(zm<h,axis=0).clip(1,len(zm)-1)
                i=upper[None];lo=(upper-1)[None]
                lowerz=np.take_along_axis(zm,lo,axis=0)[0]
                upperz=np.take_along_axis(zm,i,axis=0)[0]
                t=np.clip((h-lowerz)/(upperz-lowerz),0,1)
                agl=np.maximum(h-ground10,0)
                # Smooth no-slip continuation below the first parent wind level.
                low=np.clip(np.log1p(agl/.1)/np.log1p(np.maximum(zm[0]-ground10,.01)/.1),0,1)
                for axis,comp in enumerate(components):
                    a=np.take_along_axis(comp,lo,axis=0)[0];b=np.take_along_axis(comp,i,axis=0)[0]
                    p[k,:,:,axis]=(a*(1-t)+b*t)*low
            profiles.append(p)
            times.append(file.name.split('d04_')[1])
    if not np.isfinite(profiles).all():raise ValueError('Nonfinite parent wind')
    output.parent.mkdir(exist_ok=True,parents=True)
    np.savez_compressed(output,bare=bare,solid=solid,origin=[x0,y0,base],affine=affine,wind=np.array(profiles),times=times,lat=lat,lon=lon)
    provenance=dict(parentRun=run_names.pop(),inputSha256=sha256(output.read_bytes()).hexdigest(),
                    histories={f.name:sha256(f.read_bytes()).hexdigest() for f in history})
    output.with_suffix('.sources.json').write_text(json.dumps(provenance,indent=2)+'\n')
    print(f'{size} × {size} × {layers}; {len(retained)} roof components; {np.sum(solid>bare):,} building columns; max obstacle {solid.max()} m above grid base {base} m MSL.',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('lidar',type=Path);p.add_argument('output',type=Path);p.add_argument('history',type=Path,nargs='+')
    p.add_argument('--size',type=int,default=1536);p.add_argument('--layers',type=int,default=80)
    p.add_argument('--terrain-relative',action='store_true',help='Match parent and survey heights above their local ground')
    p.add_argument('--center',type=int,nargs=2,default=(1500,1500))
    a=p.parse_args();prepare(a.history,a.lidar,a.output,a.size,a.layers,a.center,a.terrain_relative)
