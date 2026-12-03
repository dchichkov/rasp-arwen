"""Center a memory-sized one-metre ridge patch on the club's launch point."""
from pathlib import Path
import argparse
import json
import sys

import numpy as np
from rasterio.transform import Affine
from rasterio.warp import transform

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'rhv/airport_flow'))
from prepare import prepare as flow_input


def launch_grid(lidar):
    launch=json.loads(Path(__file__).with_name('sites.json').read_text())['points'][0]
    e,n=transform('EPSG:4326','EPSG:6339',[launch['lon']],[launch['lat']])
    with np.load(lidar) as data:
        affine=Affine(*data['affine'])
        gx,gy=~affine*(e[0],n[0])
        center=tuple(round(v) for v in (gx,gy))
        ground,roof=data['terrain'],data['roofs']
    # Reserve headroom on a 48 GiB A6000 for the CUDA context and display.
    for side in range(1536,511,-32):
        x,y=center[0]-side//2,center[1]-side//2
        box=np.s_[y:y+side,x:x+side]
        levels=int(np.ceil((ground[box]+roof[box]).max())-np.floor(ground[box].min()))+66
        bytes_required=side*side*(levels*152+20)+2*levels*300*300*16
        if bytes_required<=42*2**30:break
    else:raise ValueError('No supported patch fits')
    east,north=affine*center
    print('Launch grid',side,levels,center,'centering error (UTM m)',np.hypot(east-e[0],north-n[0]),flush=True)
    return side,levels,center


def build(history,lidar,out):
    side,levels,center=launch_grid(lidar)
    flow_input(history,lidar,out,side,levels,center,terrain_relative=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('lidar',type=Path);p.add_argument('out',type=Path);p.add_argument('history',type=Path,nargs=2)
    a=p.parse_args();build(a.history,a.lidar,a.out)
