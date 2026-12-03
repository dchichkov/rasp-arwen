"""Check a building run against its matched bare-ground control at 2.5 m AGL."""
import argparse
import gzip
import json
from pathlib import Path

import numpy as np
from scipy.ndimage import distance_transform_edt


def verify(buildings,control):
    m,ref=(json.loads((path/'manifest.json').read_text()) for path in (buildings,control))
    for k in ('shape','origin','parentTimes','timeStep','sourceHash'):
        if m[k]!=ref[k]:raise ValueError(f'Mismatched control {k}')
    nx,ny,_=m['shape']
    t=m['states'][-1]['step']
    if ref['states'][-1]['step']!=t or ref['buildingColumns']!=0:raise ValueError('Control is not matched bare terrain')
    def velocity(path,step):
        buf=gzip.decompress((path/f't{step}-h2.bin.gz').read_bytes())
        return np.frombuffer(buf,'<i2').reshape(ny,nx,3)*.01
    surf=np.frombuffer(gzip.decompress((buildings/'surface.bin.gz').read_bytes()),'u1').reshape(ny,nx,2)
    bare,solid=surf.transpose(2,0,1).astype(int)
    wall=solid>bare+2
    y,x=np.indices(wall.shape)
    air=~wall&(distance_transform_edt(~wall)<18)&(x>10)&(y>10)&(x<nx-10)&(y<ny-10)
    direction=velocity(control,0)[:,:,:2].mean(axis=(0,1))
    direction/=np.linalg.norm(direction)
    lee=air&wall[np.rint(y-8*direction[1]).astype(int).clip(0,ny-1),
                 np.rint(x-8*direction[0]).astype(int).clip(0,nx-1)]
    u=velocity(buildings,t)
    if lee.sum()<100 or np.any(u[wall]!=0):raise ValueError('Invalid lee sampling or nonzero solid wind')
    obstacle,bare_speed=[np.linalg.norm(v[lee,:2],axis=1) for v in (u,velocity(control,t))]
    deficit=float(np.median(bare_speed-obstacle))
    if deficit<=.1:raise ValueError(f'Expected a measurable wake, got {deficit} m/s slowdown')
    print(json.dumps(dict(leeCells=int(lee.sum()),bareMeanMps=float(bare_speed.mean()),
                          buildingsMeanMps=float(obstacle.mean()),medianDeficitMps=deficit),indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('buildings',type=Path);p.add_argument('control',type=Path)
    a=p.parse_args();verify(a.buildings,a.control)
