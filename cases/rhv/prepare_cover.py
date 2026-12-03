"""Decode the city's one-foot categorical map, preserve its legend, and aggregate to the RHV grid."""
import argparse
import base64
from io import BytesIO
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image
from netCDF4 import Dataset
import rasterio
from rasterio.transform import Affine, from_origin, from_bounds
from rasterio.warp import reproject, Resampling, transform_bounds
import requests

SERVICE = "https://geo.sanjoseca.gov/server/rest/services/DOT/DOT_Basemap_TreeCanopyLandUseClass2012/MapServer"
# Color choices belong to the viewer; source colors are read from the official legend.
CLASSES = [
    ("Tree Canopy", "Tree canopy", "#176a49"), ("Shrubs", "Shrubs", "#57986b"),
    ("Irrigated Grass", "Irrigated grass", "#8dd16b"), ("Non-irrigated Grass", "Non-irrigated grass", "#cfcb67"),
    ("Bare Soil", "Bare soil", "#bf9259"), ("Water", "Water", "#378ec1"),
    ("Building", "Roof", "#c7644f"), ("Roads\\Railroads", "Road / rail pavement", "#565c69"),
    ("Other Paved Surfaces", "Other pavement", "#a1a5ad"),
]


def landcover_raster(cache, affine):
    out = cache / "san-jose-landcover-2012.tif"
    if out.is_file():
        return out
    colors = {source: i for i, (source, _, _) in enumerate(CLASSES, 1)}
    layers = get("/legend")["layers"]
    table = np.zeros(1 << 24, dtype="u1")
    for row in layers[0]["legend"]:
        if row["label"] == "Background":
            continue
        red, green, blue, _ = Image.open(BytesIO(base64.b64decode(row["imageData"]))).convert("RGBA").getpixel((10,10))
        table[(red<<16) + (green<<8) + blue] = colors[row["label"]]
    points = np.asarray([affine * xy for xy in ((0,0),(3000,0),(3000,3000),(0,3000))])
    w,s,e,n = transform_bounds("EPSG:6339","EPSG:2227",*points.min(axis=0),*points.max(axis=0))
    w,s,e,n = math.floor(w)-2, math.floor(s)-2, math.ceil(e)+2, math.ceil(n)+2
    tmp = cache / "san-jose-landcover-2012.partial.tif"
    with rasterio.open(tmp, "w", driver="GTiff", width=e-w, height=n-s, count=1, dtype="uint8",
                       transform=from_origin(w,n,1,1), crs="EPSG:2227", nodata=0, tiled=True, compress="deflate") as dst:
        for col in range(0,e-w,3072):
            for row in range(0,n-s,3072):
                width,height=min(3072,e-w-col), min(3072,n-s-row)
                bounds=(w+col,n-row-height,w+col+width,n-row)
                meta=get("/export",bbox=",".join(map(str,bounds)),bboxSR=2227,imageSR=2227,
                         size=f"{width},{height}",format="png32",transparent="true")
                extent=meta["extent"]
                if not np.allclose(bounds, [extent[k] for k in ("xmin","ymin","xmax","ymax")],atol=.01,rtol=0):
                    raise ValueError("Map service changed tile extent")
                r=requests.get(meta["href"],timeout=120);r.raise_for_status()
                a=np.asarray(Image.open(BytesIO(r.content)).convert("RGBA"))
                codes=table[(a[:,:,0].astype("i4")<<16)+(a[:,:,1].astype("i4")<<8)+a[:,:,2]]
                if a.shape[:2]!=(height,width) or np.any((a[:,:,3]>0)&(codes==0)):
                    raise ValueError("Unrecognized land-cover pixels or size")
                dst.write(codes,1,window=rasterio.windows.Window(col,row,width,height))
    tmp.replace(out)
    return out


def get(path, **params):
    r=requests.get(SERVICE+path, params={"f":"json",**params}, timeout=120)
    r.raise_for_status(); data=r.json()
    if "error" in data:raise ValueError(data["error"])
    return data


def write_nested_fractions(history, out, fractions, lat, lon):
    """Aggregate the common airport footprint; verify every parent-cell center."""
    with Dataset(out / "rhv-surface-fractions.nc", "w") as ds:
        ds.title = "San José surface-cover fractions inside the shared RHV 3 km footprint"
        ds.source = SERVICE
        ds.createDimension("material", len(CLASSES))
        names = ds.createVariable("material_name", str, ("material",))
        names[:] = np.array([c[1] for c in CLASSES], dtype=object)
        for domain in ("d01", "d02", "d03", "d04"):
            path = history.with_name(history.name.replace("wrfout_d04_", f"wrfout_{domain}_"))
            with Dataset(path) as wrf:
                dx = int(wrf.DX)
                ratio = dx // 10
                size = 300 // ratio
                ny, nx = wrf["XLAT"].shape[-2:]
                if dx != ratio*10 or size*ratio != 300 or (ny-size)%2 or (nx-size)%2:
                    raise ValueError(f"{domain} edges do not align with the 10 m patch")
                x0, y0 = (nx-size)//2, (ny-size)//2
                crop = np.s_[0, y0:y0+size, x0:x0+size]
                coords = [np.asarray(wrf[v][crop]) for v in ("XLAT", "XLONG")]
            group = ds.createGroup(domain)
            group.grid_spacing_m, group.cell_i0, group.cell_j0 = dx, x0, y0
            group.createDimension("y", size)
            group.createDimension("x", size)
            for key, fine, coarse in zip(("latitude","longitude"), (lat,lon), coords, strict=True):
                centers = fine.astype(float).reshape(size,ratio,size,ratio).mean(axis=(1,3))
                if not np.allclose(centers, coarse, atol=1e-5, rtol=0):
                    raise ValueError(f"{key} centers differ on {domain}")
                group.createVariable(key,"f4",("y","x"))[:] = coarse
            result = fractions.reshape(len(CLASSES),size,ratio,size,ratio).mean(axis=(2,4))
            if not np.allclose(result.mean(axis=(1,2)),fractions.mean(axis=(1,2)),atol=.00001):
                raise ValueError(f"{domain} class areas changed during aggregation")
            variable = group.createVariable("fraction", "f4", ("material","y","x"), zlib=True)
            variable.units = "1"
            variable[:] = result


def prepare(history, lidar, cache, out):
    out.mkdir(exist_ok=True,parents=True)
    with np.load(lidar) as src:
        affine=Affine(*src["affine"])
        terrain=src["terrain"].reshape(300,10,300,10).mean(axis=(1,3))
        roofs=(src["roofs"] > 1.5).reshape(300,10,300,10).mean(axis=(1,3))
    landfile=landcover_raster(cache,affine)
    with Dataset(history) as d:
        lat,lon=[np.asarray(d[name][0]) for name in ("XLAT","XLONG")]
    with rasterio.open(landfile) as src:
        raw=src.read(1)
        fractions=np.empty((len(CLASSES),300,300),"f4")
        for i, plane in enumerate(fractions,1):
            reproject((raw==i).astype("u1"), plane, src_transform=src.transform,src_crs=src.crs,
                      dst_transform=affine*Affine.scale(10), dst_crs="EPSG:6339",resampling=Resampling.average)
        if not np.allclose(fractions.sum(axis=0),1,atol=.001):
            raise ValueError("City land-cover layer does not cover the entire RHV grid")
        # Match the viewer's geographic UVs, preserving discrete class boundaries.
        tex=np.zeros((3000,3000),"u1")
        reproject(raw,tex,src_transform=src.transform,src_crs=src.crs,dst_crs="EPSG:4326",
                  dst_transform=from_bounds(lon.min(),lat.min(),lon.max(),lat.max(),3000,3000),
                  resampling=Resampling.nearest)
    palette=np.zeros((256,3),"u1")
    for i, (_,_,color) in enumerate(CLASSES,1):
        palette[i]=list(bytes.fromhex(color[1:]))
    im=Image.fromarray(tex).convert("P"); im.putpalette(palette.ravel().tolist())
    im.save(out/"surface-cover.png",optimize=True)
    np.savez_compressed(out/"surface-input.npz",fractions=fractions,terrain=terrain,lat=lat,lon=lon)
    write_nested_fractions(history, out, fractions, lat, lon)
    counts=fractions.mean(axis=(1,2))
    meta={"year":2012,"source":SERVICE,"sourceSpacingFt":1,"legend":[dict(id=i,name=name,color=color)
          for i,(_,name,color) in enumerate(CLASSES,1)],"meanFractions":counts.tolist(),
          "lidarRoofFraction":float(roofs.mean()),"roofFractionCorrelation":float(np.corrcoef(fractions[6].ravel(),roofs.ravel())[0,1])}
    (out/"surface-cover.json").write_text(json.dumps(meta,indent=2)+"\n")
    print(meta,flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("history","lidar","cache","out"):p.add_argument(k,type=Path)
    a=p.parse_args();prepare(a.history,a.lidar,a.cache,a.out)
