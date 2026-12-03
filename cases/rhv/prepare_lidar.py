"""Build an RHV ground raster and renderable roof footprints from measured lidar."""
import argparse
import json
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import laspy
import mapbox_earcut
from netCDF4 import Dataset
import numpy as np
import rasterio
from rasterio import features
from rasterio.transform import Affine
from rasterio.warp import reproject, Resampling, transform
import requests
from scipy import ndimage
from shapely.geometry import shape

TILE_BASE = "https://noaa-nos-coastal-lidar-pds.s3.amazonaws.com/laz/geoid18/9329/"
TABLE = "tileindex_ca2020_santa_clara_m9329"
UTM = "EPSG:6339"


def fetch(url, dest):
    if dest.is_file():
        return
    with requests.get(url, stream=True, timeout=120) as response:
        response.raise_for_status()
        with NamedTemporaryFile(dir=dest.parent,delete=False) as output:
            temp=Path(output.name)
            for block in response.iter_content(1024 * 1024):
                output.write(block)
        temp.replace(dest)


def grid(history):
    with Dataset(history) as d:
        lon, lat = (np.asarray(d[k][0]) for k in ("XLONG", "XLAT"))
        assert lat.shape == (300, 300) and d.DX == 10
    j, i = np.mgrid[0:300:10, 0:300:10]
    east, north = transform("EPSG:4326", UTM, lon[j,i].ravel(), lat[j,i].ravel())
    # Native 10 m mass centers lie at 5, 15, ... on this 1 m raster.
    points = np.column_stack((10*i.ravel()+5, 10*j.ravel()+5, np.ones(i.size)))
    fit = np.linalg.lstsq(points, np.column_stack((east,north)), rcond=None)[0]
    residual = np.hypot(*(points @ fit - np.column_stack((east,north))).T)
    if residual.max() > 1:
        raise ValueError("The local UTM fit misses forecast mass centers by over a metre")
    return Affine(*fit[:,0], *fit[:,1])


def ground_raster(affine, survey, cache):
    result = np.full((3000,3000), np.nan, "f4")
    for url in survey["sourceUrls"]:
        tile = cache / Path(urlsplit(url).path).name
        fetch(url, tile)
        with rasterio.open(tile) as src:
            part = np.empty_like(result)
            reproject(rasterio.band(src, 1), part, dst_crs=UTM, dst_transform=affine,
                      dst_nodata=np.nan, resampling=Resampling.bilinear)
        valid = np.isfinite(part)
        result[valid] = part[valid]
    if not np.isfinite(result).all():
        raise ValueError("Incomplete 1 m bare-earth coverage")
    return result


def roof_raster(affine, terrain, cache):
    index = cache / "tiles.gpkg"
    fetch(TILE_BASE + TABLE + ".gpkg", index)
    x, y = np.array([affine * corner for corner in ((0,0),(0,3000),(3000,3000),(3000,0))]).T
    with sqlite3.connect(index) as db:
        tiles = db.execute(f"SELECT t.filename,t.url FROM {TABLE} t JOIN rtree_{TABLE}_geom b "
                           "ON t.fid=b.id WHERE b.minx<? AND b.maxx>? AND b.miny<? AND b.maxy>?",
                           (x.max(), x.min(), y.max(), y.min())).fetchall()
    roof = np.zeros_like(terrain)
    for name, url in tiles:
        path = cache / name
        fetch(url, path)
        with laspy.open(path) as reader:
            for cloud in reader.chunk_iterator(1_000_000):
                mask = (cloud.classification == 6) & (cloud.withheld == 0)
                if not mask.any():
                    continue
                i, j = ~affine * (np.asarray(cloud.x)[mask], np.asarray(cloud.y)[mask])
                i, j = np.floor(i).astype(int), np.floor(j).astype(int)
                keep = (i >= 0) & (j >= 0) & (i < 3000) & (j < 3000)
                i, j = i[keep], j[keep]
                z = np.asarray(cloud.z)[mask][keep] - terrain[j,i]
                np.maximum.at(roof, (j,i), z)
    if not (roof > 2).any():
        raise ValueError("No classified roof returns fell inside the airport patch")
    return roof, [url for _,url in tiles]


def roof_geometry(roof, out):
    # Polygonize measured returns; bridge single-pixel sampling gaps in a roof.
    mask = ndimage.binary_closing(roof > 1.5, structure=np.ones((3,3)))
    labels, number = ndimage.label(mask)
    medians = ndimage.median(roof, np.where(roof>1.5, labels, 0), np.arange(1,number+1))
    areas = np.bincount(labels.ravel())
    vertices, indices = [], []
    count = 0
    for geom, label in features.shapes(labels.astype("i4"), mask=mask):
        label = int(label)
        if areas[label] < 12 or not np.isfinite(medians[label-1]):
            continue
        polygon = shape(geom).buffer(0).simplify(.95, preserve_topology=True)
        for part in getattr(polygon, "geoms", [polygon]):
            if part.geom_type != "Polygon" or part.area < 12:
                continue
            rings = [np.array(r.coords[:-1]) for r in (part.exterior, *part.interiors)]
            ends = np.cumsum([len(r) for r in rings], dtype="u4")
            xy = np.vstack(rings)
            triangles = mapbox_earcut.triangulate_float64(xy, ends)
            if not triangles.size:
                continue
            # Vertex format: metres east/north of the patch center, metres above bare ground.
            xy -= 1500
            h = float(medians[label-1])
            n, offset = len(xy), len(vertices)
            vertices.extend(np.column_stack((xy,np.full(n,h))))
            vertices.extend(np.column_stack((xy,np.zeros(n))))
            indices.extend(offset+triangles)
            first = 0
            for end in ends:
                for a in range(first,int(end)):
                    b = first if a+1 == end else a+1
                    indices.extend(offset+np.array([a,b,b+n,a,b+n,a+n]))
                first = int(end)
            count += 1
    vertices=np.asarray(vertices, dtype="<f4"); indices=np.asarray(indices, dtype="<u4")
    with (out/"buildings.bin").open("wb") as f:
        np.array([len(vertices), len(indices)], dtype="<u4").tofile(f)
        vertices.tofile(f); indices.tofile(f)
    return count


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for k in ("history", "survey_manifest", "cache", "out"):
        parser.add_argument(k, type=Path)
    args=parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    args.out.mkdir(parents=True, exist_ok=True)
    affine=grid(args.history)
    manifest=json.loads(args.survey_manifest.read_text())
    survey=manifest.get("survey")
    if not survey:
        from ridge_basemaps import CATALOG, SURVEY
        with Dataset(args.history) as wrf:
            lat,lon=(np.asarray(wrf[k][0]) for k in ("XLAT","XLONG"))
        bbox=",".join(str(v) for v in (lon.min()-.001,lat.min()-.001,lon.max()+.001,lat.max()+.001))
        query=requests.get(CATALOG,params={"datasets":"Digital Elevation Model (DEM) 1 meter",
                           "bbox":bbox,"max":100},timeout=45)
        query.raise_for_status()
        survey={"sourceUrls":sorted({v["downloadURL"] for v in query.json()["items"] if SURVEY in v["title"]})}
    dem=ground_raster(affine, survey, args.cache)
    roofs, tiles=roof_raster(affine, dem, args.cache)
    np.savez_compressed(args.out/"rhv-lidar.npz", terrain=dem, roofs=roofs, affine=np.array(affine[:6]))
    count=roof_geometry(roofs,args.out)
    (args.out/"lidar-source.json").write_text(json.dumps(dict(buildings=count, gridSpacingM=1,
        lidar=tiles, dem=survey["sourceUrls"], classifier=6), indent=2)+"\n")
    print(f"{count} roof polygons; {len(tiles)} lidar tiles; {(roofs>1.5).mean():.1%} roof coverage.")
