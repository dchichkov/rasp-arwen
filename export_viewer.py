"""Export one complete nested forecast for the browser viewer."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import tempfile

import numpy as np
from netCDF4 import Dataset
from PIL import Image
from scipy.ndimage import uniform_filter

from rasp_plot import (GRAVITY, SITES, MS_TO_FPM, MS_TO_KT, at_height, destagger,
                       frame_inventory, read, sectional_image, wind_rotation)

# Denser sampling in the first few hundred feet. These are interpolated AGL surfaces.
HEIGHTS_FT = np.array([50, 75, 100, 150, 200, 300, 500, 750, 1000, 1500, 2000, 3000, 4500, 6000])
HEIGHTS_M = HEIGHTS_FT * 0.3048
DOMAINS = {"d01": 1500, "d02": 500, "d03": 100}


def local_mean(values, valid):
    """5 x 5 box, excluding points outside the domain and unsupported columns."""
    numerator = uniform_filter(np.where(valid, values, 0.), size=5, mode="constant")
    weight = uniform_filter(valid.astype(float), size=5, mode="constant")
    return np.divide(numerator, weight, out=np.full_like(values, np.nan), where=weight >= .19)


def warm_anomaly(theta_v, centers, terrain):
    """Compare nearby air at matched MSL heights; ignore terrain below the model."""
    z = centers + terrain
    start = np.floor(z[0].min() / 25) * 25
    stop = np.ceil((terrain.max() + HEIGHTS_M[-1]) / 25) * 25 + 25
    levels = np.arange(start, stop + 1, 25)
    background = []
    for height in levels:
        valid = (z[0] <= height) & (z[-1] >= height)
        values = at_height(theta_v, z, height)
        background.append(local_mean(values, valid))
    background = np.stack(background)
    y, x = np.indices(terrain.shape)
    for height in HEIGHTS_M:
        pos = (terrain + height - start) / 25
        lower = np.floor(pos).astype(int)
        frac = pos - lower
        surrounding = background[lower, y, x] * (1 - frac) + background[lower + 1, y, x] * frac
        yield at_height(theta_v, centers, height) - surrounding


def volume(nc, index, terrain):
    interfaces = (read(nc, "PH", index) + read(nc, "PHB", index)) / GRAVITY - terrain
    centers = destagger(interfaces, 0)
    if (np.diff(interfaces, axis=0) <= 0).any() or centers[0].max() > HEIGHTS_M[0] or centers[-1].min() < HEIGHTS_M[-1]:
        raise ValueError("Export heights exceed the supported model column")
    # W is already on vertical interfaces. T and water species are at mass centers.
    wind = read(nc, "W", index)
    theta = read(nc, "T", index) + 300.
    theta_v = theta * (1 + .61 * read(nc, "QVAPOR", index))
    valid = np.ones(terrain.shape, dtype=bool)
    output = []
    for height, anomaly in zip(HEIGHTS_M, warm_anomaly(theta_v, centers, terrain)):
        w = at_height(wind, interfaces, height)
        mean = local_mean(w, valid)
        sigma = np.sqrt(np.maximum(local_mean(w*w, valid) - mean*mean, 0.))
        warm_lift = np.where(anomaly >= .15, np.maximum(w, 0.), 0.)
        fields = np.stack([w, warm_lift, sigma], axis=-1) * MS_TO_FPM
        if not np.isfinite(fields).all() or np.abs(fields).max() >= 32767:
            raise ValueError("Field cannot be encoded as signed ft/min")
        output.append(np.rint(fields).astype("<i2"))
    return np.stack(output)


def surface_wind(nc, index):
    lon, lat = (read(nc, k, index) for k in ("XLONG", "XLAT"))
    cos, sin = wind_rotation(nc, index, lon, lat)
    u, v = (read(nc, k, index) for k in ("U10", "V10"))
    return (np.stack([u*cos - v*sin, u*sin + v*cos], axis=-1) * MS_TO_KT).astype("<f4")


def geometry(nc, index, out, domain, sectional, basemap_cache, site):
    lon, lat, terrain = [read(nc, key, index) for key in ("XLONG", "XLAT", "HGT")]
    y, x = np.unravel_index(np.argmin(((lon - site.lon)*np.cos(np.deg2rad(site.lat)))**2
                                      + (lat - site.lat)**2), lon.shape)
    ny, nx = lon.shape
    if not (0 < x < nx-1 and 0 < y < ny-1):
        raise ValueError(f"{site.name} is outside the grid interior")
    jac = [[lon[y,x+1]-lon[y,x], lon[y+1,x]-lon[y,x]],
           [lat[y,x+1]-lat[y,x], lat[y+1,x]-lat[y,x]]]
    launch = np.array([x,y]) + np.linalg.solve(jac, [site.lon-lon[y,x], site.lat-lat[y,x]])
    info = dict(id=domain, nx=nx, ny=ny, dx=int(nc.DX), launch=launch.tolist())
    uv = [(lon-lon.min()) / np.ptp(lon), (lat.max()-lat) / np.ptp(lat)]
    if basemap_cache:
        from ridge_basemaps import aerial
        aerial(info, lon, lat, out, basemap_cache)
    if sectional:
        chart, _ = sectional_image(sectional, lon, lat, size=1800)
        image = Image.fromarray(chart)
        info["chart"] = f"{domain}-sectional.webp"
        image.save(out / info["chart"], quality=88)
    np.stack([terrain, *uv], axis=-1).astype("<f4").tofile(out / f"{domain}-terrain.bin")
    return info


def export(run, out, sectional, basemap_cache=None, start=None, end=None, site=SITES["ed-levin"]):
    manifest = {"heightsFt": HEIGHTS_FT.tolist(), "domains": [], "source": run.name, "site": site._asdict()}
    domains = DOMAINS.copy()
    if any(p.is_file() and p.suffix in {"", ".nc", ".nc4"} for p in run.rglob("wrfout_d04_*")):
        domains["d04"] = 10
    inventories = {domain: frame_inventory(run, domain) for domain in domains}
    # Start the combined view when the innermost nest has its first history.
    first = min(inventories[next(reversed(domains))])
    if start is not None:
        first = max(first, start)
    for domain, dx in domains.items():
        frames = {t: entry for t, entry in inventories[domain].items() if t >= first and (end is None or t <= end)}
        if not frames: raise ValueError(f"No {domain} history in the selected time window")
        times = [t.isoformat() + "Z" for t in sorted(frames)]
        if times != manifest.setdefault("times", times):
            raise ValueError(f"{domain} history times differ from the parent")
        for frame, time in enumerate(sorted(frames)):
            path, index = frames[time]
            with Dataset(path) as nc:
                if not np.isclose(float(nc.DX), dx):
                    raise ValueError(f"Unexpected {domain} grid spacing")
                if frame == 0:
                    manifest["domains"].append(geometry(nc, index, out, domain, sectional, basemap_cache, site))
                    stored_ground = np.fromfile(out / f"{domain}-terrain.bin", "<f4").reshape(nc["HGT"].shape[-2:] + (3,))[:, :, 0]
                terrain = read(nc, "HGT", index)
                if not np.array_equal(stored_ground, terrain):
                    raise ValueError(f"{domain} rendered ground differs from model HGT at {time}")
                fields = volume(nc, index, terrain)
                fields.tofile(out / f"{domain}-{frame}.bin")
                surface_wind(nc, index).tofile(out / f"{domain}-{frame}-wind.bin")
            print(f"{domain} {time} UTC", flush=True)
    if site == SITES["rhv"]:
        manifest["inspectionDomain"] = next(reversed(domains))
        manifest["eastHillsCamera"] = {"x": 6, "y": 1.8, "span": 8, "az": -1.12, "pitch": .32}
    elif site == SITES["ed-levin-300"]:
        manifest["inspectionDomain"] = next(reversed(domains))
    elif basemap_cache:
        from ridge_basemaps import survey_terrain
        manifest["survey"] = survey_terrain(out, basemap_cache, site)
    for asset in Path(__file__).with_name("viewer").iterdir():
        if asset.is_file():
            shutil.copyfile(asset, out / asset.name)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def utc_timestamp(value):
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return timestamp.astimezone(timezone.utc).replace(tzinfo=None) if timestamp.tzinfo else timestamp


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="one run containing d01, d02 and d03 history")
    parser.add_argument("--out", type=Path, required=True, help="new directory for the static site")
    parser.add_argument("--sectional", type=Path)
    parser.add_argument("--basemap-cache", type=Path, help="add Santa Clara County lidar relief and NAIP aerials; cache imagery here")
    parser.add_argument("--from-utc", type=utc_timestamp, help="First valid time to export, inclusive")
    parser.add_argument("--through-utc", type=utc_timestamp, help="Last valid time to export, inclusive")
    parser.add_argument("--site", choices=SITES, default="ed-levin")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("--out already exists; select a new directory")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
        site = Path(tmp) / "site"
        site.mkdir()
        export(args.run, site, args.sectional, args.basemap_cache, args.from_utc, args.through_utc, SITES[args.site])
        site.rename(args.out)
