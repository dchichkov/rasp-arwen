"""Build all Ed Levin material fractions and the 1 m source terrain on the actual ArWen grid."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'rhv'))
from parent_cover import prepare as regional_cover
from prepare_lidar import grid,ground_raster,roof_raster
from prepare_nested import prepare as nested_inputs


def main(history,cache,assets,roofs=False):
    affine=grid(history)
    urls=['https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/1m/Projects/CA_SantaClaraCounty_2020_A20/TIFF/'
          +f'USGS_1M_10_x{x}y415_CA_SantaClaraCounty_2020_A20.tif' for x in (59,60)]
    ground=ground_raster(affine,{'sourceUrls':urls},cache)
    if roofs:
        roof,tiles=roof_raster(affine,ground,cache)
        np.savez_compressed(assets/'lidar.npz',terrain=ground,roofs=roof,affine=affine[:6])
        (assets/'lidar-sources.json').write_text(json.dumps(dict(ground=urls,buildings=tiles),indent=2))
        for side in (1536,1152,1024,960,896,832,768):
            start=(3000-side)//2
            g=ground[start:start+side,start:start+side];r=roof[start:start+side,start:start+side]
            relief=int(np.ceil((g+r).max())-np.floor(g.min()))+2
            layers=relief+64
            print(side,'m, relief',relief,'required levels',layers,'population GiB',round(side**2*layers*152/2**30,2),flush=True)
        return
    regional_cover(history,cache,assets,domains=('d01','d02','d03','d04'))
    nested_inputs(history,assets,cache,inner_terrain=ground.reshape(300,10,300,10).mean(axis=(1,3)))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('history','cache','assets'):p.add_argument(k,type=Path)
    p.add_argument('--roofs',action='store_true')
    a=p.parse_args();main(a.history,a.cache,a.assets,a.roofs)
