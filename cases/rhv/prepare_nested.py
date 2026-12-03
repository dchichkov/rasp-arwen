"""Compute area fractions on all four centered RHV grids, conserving each child footprint."""
import argparse
import json
from pathlib import Path

from netCDF4 import Dataset
import numpy as np
from PIL import Image
import rasterio
from scipy.interpolate import RegularGridInterpolator

from parent_cover import WORLD, WORLD_TO_VIEW


def regional_fractions(lat, lon, maps, world):
    # Midpoint quadrature in model coordinates. Each sample covers an equal
    # fraction of the model cell. Look beyond a map's bounding box in the
    # enclosing map, then in the regional source for the outer half-cell.
    ny, nx = lat.shape
    n = 32
    coords = RegularGridInterpolator((np.arange(ny), np.arange(nx)),
                                     np.stack((lat,lon),axis=-1), bounds_error=False,fill_value=None)
    result = np.zeros((15,ny,nx),dtype='f4')
    wx = world.transform
    remap = np.zeros(256,'u1')
    for raw, material in WORLD_TO_VIEW.items():
        remap[raw] = material
    for j in range(ny):
        offsets = (np.arange(n)+.5)/n-.5
        y,x = np.meshgrid(j+offsets, (np.arange(nx)[:,None]+offsets).ravel(), indexing='ij')
        la,lo = np.moveaxis(coords((y,x)),-1,0)
        samples = np.zeros(y.shape,'u1')
        for img,(w,s,e,t) in maps:
            valid = (samples==0)&(lo>=w)&(lo<e)&(la>s)&(la<=t)
            px=((lo[valid]-w)*img.shape[1]/(e-w)).astype(int)
            py=((t-la[valid])*img.shape[0]/(t-s)).astype(int)
            samples[valid]=img[py,px]
        holes=samples==0
        if holes.any():
            rows=np.floor((la[holes]-wx.f)/wx.e).astype(int)
            cols=np.floor((lo[holes]-wx.c)/wx.a).astype(int)
            r,c=rows.min(),cols.min()
            pixels=world.read(1,window=((r,rows.max()+1),(c,cols.max()+1)))
            samples[holes]=remap[pixels[rows-r,cols-c]]
        if np.any(samples==0):
            raise ValueError("Unclassified source pixels")
        for idx in np.unique(samples):
            result[idx-1,j]=(samples==idx).reshape(n,nx,n).mean(axis=(0,2))
    return result


def prepare(history,assets,cache,inner_terrain=None):
    info=json.loads((assets/'regional-cover.json').read_text())['domains']
    output={}
    maps=[]
    dx={}
    with rasterio.open(cache/WORLD) as world:
        for ident in ('d01','d02','d03','d04'):
            with Dataset(history.with_name(history.name.replace('wrfout_d04_',f'wrfout_{ident}_'))) as wrf:
                lat,lon=(np.asarray(wrf[k][0]) for k in ('XLAT','XLONG'))
                dx[ident]=round(wrf.DX)
            output[ident+'_lat'],output[ident+'_lon']=lat,lon
            if ident=='d04' and inner_terrain is None:
                with np.load(assets/'surface-input.npz') as src:
                    if not np.allclose(src['lat'],lat,atol=1e-6,rtol=0) or not np.allclose(src['lon'],lon,atol=1e-6,rtol=0):
                        raise ValueError("Airport source shifted")
                    frac=np.pad(src['fractions'],((0,6),(0,0),(0,0)))
                    output['d04_terrain']=src['terrain']
            else:
                with Image.open(assets/f'{ident}-surface-cover.png') as img:
                    maps.insert(0,(np.array(img),info[ident]['bounds']))
                frac=regional_fractions(lat,lon,maps,world)
            if not np.allclose(frac.sum(axis=0),1,rtol=0,atol=.001):
                raise ValueError(f'Incomplete {ident} fractions')
            output[ident+'_fractions']=frac/frac.sum(axis=0)
    for parent,child in [('d03','d04'),('d02','d03'),('d01','d02')]:
        ratio=dx[parent]//dx[child]
        cf,pf=(output[k+'_fractions'] for k in (child,parent))
        _,ny,nx=cf.shape
        h,w=ny//ratio,nx//ratio
        y,x=(pf.shape[1]-h)//2,(pf.shape[2]-w)//2
        for coord in ('lat','lon'):
            sub=output[child+'_'+coord].astype(float).reshape(h,ratio,w,ratio).mean(axis=(1,3))
            if not np.allclose(sub,output[parent+'_'+coord][y:y+h,x:x+w],atol=1e-5,rtol=0):
                raise ValueError(f'Unaligned {child} and {parent} {coord} cells')
        pf[:,y:y+h,x:x+w]=cf.reshape(15,h,ratio,w,ratio).mean(axis=(2,4))
    if inner_terrain is not None:
        output['d04_terrain']=inner_terrain
    np.savez_compressed(assets/'nested-input.npz',**output)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('history','assets','cache'):p.add_argument(key,type=Path)
    args=p.parse_args();prepare(args.history,args.assets,args.cache)
