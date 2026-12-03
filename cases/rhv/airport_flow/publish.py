"""Publish the solver's voxel surfaces and sampled wind without resampling either."""
import argparse
import gzip
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image
from scipy.ndimage import map_coordinates


def faces(bare,solid):
    """Run-length quads for each horizontal top and each exposed voxel side."""
    ny,nx=solid.shape
    records=[]
    roof=solid>bare
    for y in range(ny):
        # Include material in the key so roofs retain their roof identity.
        codes=2*solid[y].astype('i4')+roof[y]
        edges=np.r_[0,np.where(np.diff(codes))[0]+1,nx]
        start=edges[:-1]
        records.append(np.column_stack([start,np.full(len(start),y),solid[y,start],np.diff(edges),
                                         np.ones_like(start),np.zeros_like(start),roof[y,start]]))
    for axis in (0,1):
        diff=np.diff(solid.astype('i2'),axis=axis)
        y,x=np.nonzero(diff);delta=diff[y,x]
        low=np.minimum(solid[y,x],solid[y+(axis==0),x+(axis==1)])
        high_y=y+(axis==0)*(delta>0);high_x=x+(axis==1)*(delta>0)
        records.append(np.column_stack([x+(axis==1),y+(axis==0),low,np.ones_like(x),abs(delta),
                                        (1 if axis==1 else 3)+(delta>0).astype(int),roof[high_y,high_x]]))
    return np.concatenate(records).astype('<u2')


def edge_faces(solid,terrain,origin):
    """Join the edge of each voxel to the triangles in the enclosing 10 m surface."""
    ny,nx=solid.shape
    ox,oy,base=origin

    def parent_height(x,y):
        gx=(x+ox)/10-.5
        gy=(y+oy)/10-.5
        i,j=np.floor(gx).astype(int),np.floor(gy).astype(int)
        fx,fy=gx-i,gy-j
        sw,se,nw,ne=terrain[j,i],terrain[j,i+1],terrain[j+1,i],terrain[j+1,i+1]
        return np.where(fx+fy<=1,sw*(1-fx-fy)+se*fx+nw*fy,
                        se*(1-fy)+nw*(1-fx)+ne*(fx+fy-1))-base

    walls=[]
    for side in range(1,5):
        along_y=side<=2
        k=np.arange(ny if along_y else nx)
        if along_y:
            x,y=np.full_like(k,0 if side==1 else nx),k
            top=solid[:,0 if side==1 else -1]
        else:
            x,y=k,np.full_like(k,0 if side==3 else ny)
            top=solid[0 if side==3 else -1,:]
        a=parent_height(x,y)
        b=parent_height(x+(not along_y),y+along_y)
        low=np.floor(np.minimum(np.minimum(a,b),top))
        high=np.ceil(np.maximum(np.maximum(a,b),top))
        walls.append(np.column_stack((x,y,low,np.ones_like(k),high-low,np.full_like(k,side),np.full_like(k,2))))
    return np.concatenate(walls).astype('i4').astype('<u2')


def publish(run,parent,output):
    m=json.loads((run/'manifest.json').read_text())
    parent_manifest=json.loads((parent/'manifest.json').read_text())
    if m['parentRun']!=parent_manifest['source']:raise ValueError('This 10 m forecast did not drive the airfield run')
    nx,ny,nz=m['shape'];ox,oy,zbase=m['origin']
    surface=np.frombuffer(gzip.decompress((run/'surface.bin.gz').read_bytes()),'u1' if m.get('surfaceBytes',1)==1 else '<u2').reshape(ny,nx,2)
    bare,solid=surface.transpose(2,0,1)
    if int((solid>bare).sum())!=m['buildingColumns']:raise ValueError('Geometry differs from the solver')
    output.mkdir(parents=True,exist_ok=True)
    for file in run.glob('*.gz'):
        shutil.copyfile(file,output/file.name)
    terrain=np.fromfile(parent/'d04-terrain.bin','<f4').reshape(300,300,3)
    quads=np.concatenate((faces(bare,solid),edge_faces(solid,terrain[:,:,0],m['origin'])))
    with gzip.open(output/'faces.bin.gz','wb',compresslevel=4) as gz:gz.write(quads.tobytes())
    # Sample the same registered NAIP texture used by the 10 m parent. Heights
    # and obstacle geometry still come directly from the fine voxel grid.
    y,x=np.mgrid[0:ny,0:nx]
    coords=[(y+oy+.5)/10-.5,(x+ox+.5)/10-.5]
    uv=[map_coordinates(terrain[:,:,i],coords,order=1) for i in (1,2)]
    photo=np.array(Image.open(parent/'d04-aerial.jpg').convert('RGB'))
    py=(photo.shape[0]-1)*uv[1];px=(photo.shape[1]-1)*uv[0]
    pic=np.stack([map_coordinates(photo[:,:,i],(py,px),order=1) for i in range(3)],axis=-1)
    Image.fromarray(pic).save(output/'floor.jpg',quality=89)
    files=Path(__file__).parent/'web'
    for file in files.iterdir():shutil.copyfile(file,output/file.name)
    viewer=Path(__file__).resolve().parents[3]/'viewer'
    for name in ('render.js','mesh.js','viewer.css','waypoints.js'):shutil.copyfile(viewer/name,output/name)
    for name in ('d04-terrain.bin','d04-aerial.jpg'):shutil.copyfile(parent/name,output/name)
    if parent_manifest.get('waypoints'):
        patch=next(d for d in parent_manifest['domains'] if d['id']=='d04')
        for key in ('cover','materialFractions'):
            shutil.copyfile(parent/patch[key],output/patch[key])
        m.update(siteKind='ridge',waypoints=parent_manifest['waypoints'],cover=patch['cover'],
                 materialFractions=patch['materialFractions'],coverLegend=parent_manifest['coverLegend'])
    m['faces']=len(quads)
    tmp=output/'manifest.tmp';tmp.write_text(json.dumps(m,indent=2)+'\n');tmp.replace(output/'manifest.json')
    print(f'Published {len(quads):,} native voxel faces and {len(m["states"])} times',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('run','parent','output'):p.add_argument(k,type=Path)
    a=p.parse_args();publish(a.run,a.parent,a.output)
