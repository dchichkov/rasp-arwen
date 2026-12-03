"""Prepare Santa Clara County survey relief and offline USDA/CDFW aerial textures."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import shutil

import numpy as np
import rasterio
from PIL import Image
import requests
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform, transform_bounds

from rasp_plot import SITES

AERIAL = "https://gis.wildlife.ca.gov/images/rest/services/Base_Remote_Sensing/NAIP_2022/ImageServer/exportImage"
CATALOG = "https://tnmaccess.nationalmap.gov/api/v1/products"
SURVEY = "CA_SantaClaraCounty_2020_A20"


def texture_coords(lon, lat):
    west, south, east, north = lon.min(), lat.min(), lon.max(), lat.max()
    return [(lon-west)/(east-west), (north-lat)/(north-south)]


def aerial(info, lon, lat, out, cache):
    bounds = [float(lon.min()), float(lat.min()), float(lon.max()), float(lat.max())]
    west, south, east, north = bounds
    ratio = (east-west)*np.cos(np.deg2rad((south+north)/2))/(north-south)
    width = round(3072*min(1, ratio))
    height = round(3072*min(1, 1/ratio))
    params = dict(bbox=",".join(map(str, bounds)), bboxSR=4326, imageSR=4326,
                  size=f"{width},{height}", adjustAspectRatio="false", format="jpg",
                  interpolation="RSP_BilinearInterpolation", f="json")
    key = sha256(requests.Request("GET", AERIAL, params=params).prepare().url.encode()).hexdigest()[:16]
    cache.mkdir(parents=True, exist_ok=True)
    cached = cache / f"naip2022-{key}.jpg"
    if not cached.exists():
        result = requests.get(AERIAL, params=params, timeout=120)
        result.raise_for_status()
        meta = result.json()
        if "error" in meta:
            raise ValueError(f"NAIP service: {meta['error']}")
        extent = meta["extent"]
        actual = [extent[k] for k in ("xmin","ymin","xmax","ymax")]
        if extent["spatialReference"]["wkid"] != 4326 or not np.allclose(actual, bounds, atol=1e-7, rtol=0):
            raise ValueError("Aerial export did not honor the requested geographic extent")
        img = requests.get(meta["href"], timeout=120)
        img.raise_for_status()
        with Image.open(BytesIO(img.content)) as photo:
            if photo.size != (width,height) or photo.format != "JPEG":
                raise ValueError("Unexpected aerial image format or size")
            photo.verify()
        from tempfile import NamedTemporaryFile
        with NamedTemporaryFile(dir=cache, delete=False) as tmp:
            tmp.write(img.content)
        Path(tmp.name).replace(cached)
    name = info["id"] + "-aerial.jpg"
    shutil.copyfile(cached, out / name)
    info["aerial"] = name


def survey_terrain(out, cache, site=SITES["ed-levin"]):
    # Pixel centers span +/-1.5 km around the same site as the forecast.
    dx, n = 5, 601
    half = dx*n/2
    crs = rasterio.crs.CRS.from_string(
        f"+proj=aeqd +lat_0={site.lat} +lon_0={site.lon} +datum=WGS84 +units=m")
    bounds = transform_bounds(crs, "EPSG:4326", -half, -half, half, half)
    query = requests.get(CATALOG, params={"datasets":"Digital Elevation Model (DEM) 1 meter",
                         "bbox":",".join(map(str,bounds)), "max":100}, timeout=30)
    query.raise_for_status()
    urls = sorted({item["downloadURL"] for item in query.json()["items"] if SURVEY in item["title"]})
    terrain = np.full((n,n), np.nan, dtype=np.float32)
    for url in urls:
        with rasterio.open(url) as src:
            if not np.allclose(src.res, [1,1]):
                raise ValueError(f"Expected 1 m survey raster: {url}")
            with WarpedVRT(src, crs=crs, transform=from_origin(-half,half,dx,dx),
                           width=n, height=n, nodata=np.nan, dtype="float32",
                           resampling=Resampling.average) as vrt:
                sample = vrt.read(1)
                np.copyto(terrain, sample, where=np.isnan(terrain))
    if not np.isfinite(terrain).all():
        raise ValueError("The selected lidar project does not cover the complete inspection mesh")
    terrain = terrain[::-1]  # browser row zero is south
    xy = (np.arange(n)-(n-1)/2)*dx
    x,y = np.meshgrid(xy,xy)
    lon,lat = [np.asarray(v).reshape(n,n) for v in transform(crs, "EPSG:4326", x.ravel(), y.ravel())]
    info = dict(id="survey", nx=n, ny=n, dx=dx, launch=[(n-1)/2]*2, sourceUrls=urls)
    np.stack([terrain, *texture_coords(lon,lat)], axis=-1).astype("<f4").tofile(out/"survey-terrain.bin")
    aerial(info, lon, lat, out, cache)
    return info
