"""Build continuous parent-grid context using city classes and regional WorldCover."""
import argparse
import base64
import json
import math
from io import BytesIO
from pathlib import Path

from netCDF4 import Dataset
import numpy as np
from PIL import Image
import rasterio
from rasterio.transform import from_bounds, from_origin
from rasterio.warp import reproject, Resampling, transform_bounds
import requests

from prepare_cover import CLASSES, SERVICE, get

WORLD = "ESA_WorldCover_10m_2021_v200_N36W123_Map.tif"
URL = "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/" + WORLD
# Distinguish generic WorldCover grassland and built-up land from the city's
# more specific grass, roof and paved classes. Shared categories keep one color.
EXTRA = {10:("Grassland","#a3be74"),11:("Built-up","#ba929a"),12:("Cropland","#ddb45e"),
         13:("Wetland","#61afa5"),14:("Snow / ice","#dce8eb"),15:("Moss / lichen","#9baf89")}
WORLD_TO_VIEW = {10:1,20:2,30:10,40:12,50:11,60:5,70:14,80:6,90:13,95:13,100:15}


def city_sample(bounds, cache, domain, pixels):
    # Request square pixels in the service's native CRS; nearest class colors are
    # checked against the official legend and transparent areas remain uncovered.
    west,south,east,north=transform_bounds("EPSG:4326","EPSG:2227",*bounds)
    spacing=math.ceil(max(east-west,north-south)/pixels)
    x0,y1=math.floor(west),math.ceil(north)
    width,height=math.ceil((east-x0)/spacing),math.ceil((y1-south)/spacing)
    box=(x0,y1-height*spacing,x0+width*spacing,y1)
    file=cache/f"city-{domain}-{x0}-{y1}-{spacing}-{width}x{height}.png"
    if not file.is_file():
        reply=get("/export",bbox=",".join(map(str,box)), bboxSR=2227,imageSR=2227,
                  size=f"{width},{height}",format="png32",transparent="true")
        extent=reply["extent"]
        if not np.allclose(box,[extent[k] for k in ("xmin","ymin","xmax","ymax")],atol=.05,rtol=0):
            raise ValueError("City service returned an unexpected map extent")
        result=requests.get(reply["href"],timeout=120);result.raise_for_status()
        file.write_bytes(result.content)
    with Image.open(file) as image:
        if image.size!=(width,height):raise ValueError("City image dimensions mismatch")
        a=np.asarray(image.convert("RGBA"))
    names={c[0]:i for i,c in enumerate(CLASSES,1)}
    table=np.zeros(1<<24,'u1')
    for item in get("/legend")["layers"][0]["legend"]:
        if item["label"]=="Background":continue
        r,g,b,_=Image.open(BytesIO(base64.b64decode(item["imageData"]))).convert("RGBA").getpixel((10,10))
        table[(r<<16)+(g<<8)+b]=names[item["label"]]
    codes=table[(a[:,:,0].astype("i4")<<16)+(a[:,:,1].astype("i4")<<8)+a[:,:,2]]
    if np.any((a[:,:,3]>0)&(codes==0)):raise ValueError("Unknown city land-cover colors")
    codes[a[:,:,3]==0]=0
    return codes,from_origin(x0,y1,spacing,spacing)


def prepare(history,cache,out,domains=("d01","d02","d03")):
    catalog={i:(name,color) for i,(_,name,color) in enumerate(CLASSES,1)}
    catalog.update(EXTRA)
    colors=np.zeros((256,3),"u1")
    for i,(_,hexcode) in catalog.items():colors[i]=list(bytes.fromhex(hexcode[1:]))
    palette=np.zeros(256,"u1")
    for raw,view in WORLD_TO_VIEW.items():palette[raw]=view
    file=cache/WORLD
    if not file.exists():
        from urllib.request import urlretrieve
        temp=file.with_suffix(".part")
        urlretrieve(URL,temp);temp.replace(file)
    used=set();stats={}
    with rasterio.open(file) as src:
        for d in domains:
            with Dataset(history.with_name(history.name.replace("wrfout_d04_", f"wrfout_{d}_"))) as wrf:
                lon,lat=[np.asarray(wrf[k][0]) for k in ("XLONG","XLAT")]
            bounds=(float(lon.min()),float(lat.min()),float(lon.max()),float(lat.max()))
            nx=2400;ny=round(nx*(bounds[3]-bounds[1])/((bounds[2]-bounds[0])*np.cos(np.deg2rad(lat.mean()))))
            transform=from_bounds(*bounds,nx,ny)
            raster=np.zeros((ny,nx),"u1")
            reproject(rasterio.band(src,1),raster,src_transform=src.transform,src_crs=src.crs,
                      dst_crs="EPSG:4326",dst_transform=transform,resampling=Resampling.nearest)
            world=palette[raster]
            city,citytransform=city_sample(bounds,cache,d,3000)
            overlay=np.zeros_like(raster)
            reproject(city,overlay,src_transform=citytransform,src_crs="EPSG:2227",dst_crs="EPSG:4326",
                      dst_transform=transform,resampling=Resampling.nearest)
            valid=overlay!=0
            world[valid]=overlay[valid]
            if np.any(world==0):raise ValueError(f"Incomplete coverage on {d}: {np.sum(world==0)} pixels")
            used.update(np.unique(world).tolist())
            stats[d]={"cityPercent":round(float(100*valid.mean()),2),"size":[nx,ny],"bounds":bounds}
            image=Image.fromarray(world).convert("P");image.putpalette(colors.ravel().tolist())
            image.save(out/f"{d}-surface-cover.png",optimize=True)
    data={"legend":[dict(id=i,name=catalog[i][0],color=catalog[i][1]) for i in sorted(used|set(range(1,10)))],
          "citySource":SERVICE,"regionalSource":URL,"credit":"ESA WorldCover 2021 v200 (CC BY 4.0)", "domains":stats}
    (out/"regional-cover.json").write_text(json.dumps(data,indent=2)+"\n")
    print(json.dumps(stats),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("history","cache","out"):p.add_argument(k,type=Path)
    a=p.parse_args();prepare(a.history,a.cache,a.out)
