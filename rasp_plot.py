"""Read ArWen WRF history and plot preliminary RASP-style products."""
import argparse
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple

import matplotlib.pyplot as plt
from matplotlib.colors import BoundaryNorm
from netCDF4 import Dataset, chartostring
import numpy as np


GRAVITY = 9.81
M_TO_FT = 1 / 0.3048
MS_TO_FPM = 60 * M_TO_FT
MS_TO_KT = 3600 / 1852


class Site(NamedTuple):
    name: str
    region: str
    lon: float
    lat: float


SITES = {
    "ed-levin": Site("Ed Levin", "Diablo Range", -121.8613, 37.4754),
    "ed-levin-300": Site("Ed Levin", "Diablo Range", -121.864628, 37.461134),
    "rhv": Site("Reid–Hillview (KRHV)", "Santa Clara Valley", -121.819833, 37.332833),
}


def read(nc, name, index):
    variable = nc[name]
    data = variable[index] if variable.dimensions[0] == "Time" else variable[:]
    array = np.ma.asarray(data, dtype=float).filled(np.nan)
    if not np.isfinite(array).all():
        raise ValueError(f"{name} contains missing or non-finite values")
    return array


def destagger(array, axis):
    return (np.take(array, range(array.shape[axis] - 1), axis=axis)
            + np.take(array, range(1, array.shape[axis]), axis=axis)) / 2


def wind_rotation(nc, index, lon, lat):
    if "COSALPHA" in nc.variables and "SINALPHA" in nc.variables:
        return read(nc, "COSALPHA", index), read(nc, "SINALPHA", index)
    east = np.gradient(lon, axis=-1) * np.cos(np.deg2rad(lat))
    north = np.gradient(lat, axis=-1)
    length = np.hypot(east, north)
    return east / length, north / length


def at_height(field, levels, target):
    target = np.clip(target, levels[0], levels[-1])
    upper = np.clip(np.sum(levels < target, axis=0), 1, levels.shape[0] - 1)
    lower = upper - 1

    def take(values, indices):
        return np.take_along_axis(values, indices[None], axis=0)[0]

    lower_height = take(levels, lower)
    weight = (target - lower_height) / (take(levels, upper) - lower_height)
    return take(field, lower) * (1 - weight) + take(field, upper) * weight


def diagnostics(nc, index, lat, lon, terrain):
    def field(name):
        return read(nc, name, index)

    pbl_off = getattr(nc, "BL_PBL_PHYSICS", None) == 0
    depth = np.zeros_like(terrain) if pbl_off else np.maximum(field("PBLH"), 0.0)
    interfaces = (field("PH") + field("PHB")) / GRAVITY - terrain
    centers = destagger(interfaces, 0)
    if np.any(np.diff(centers, axis=0) <= 0):
        raise ValueError("Geopotential heights are not vertically ordered")

    cosine, sine = wind_rotation(nc, index, lon, lat)

    def rotate(u, v):
        return u * cosine - v * sine, u * sine + v * cosine

    ue, vn = rotate(field("U10"), field("V10"))
    u, v = rotate(destagger(field("U"), -1), destagger(field("V"), -2))
    w = destagger(field("W"), 0)
    surface_wind = (np.hypot(ue, vn) * MS_TO_KT, "kt", (ue, vn))

    # ArWen's PBL-off LES has no diagnosed PBLH. Plot actual height slices.
    if not np.any(depth > 0):
        products = {"Surface wind · 10 m AGL": surface_wind}
        if np.any(centers[0] > 50):
            raise ValueError("The first model level is above 50 m AGL")
        for height in (50, 100, 200):
            layer = at_height(u, centers, height), at_height(v, centers, height)
            products[f"Wind · {height} m AGL"] = (np.hypot(*layer) * MS_TO_KT, "kt", layer)
        products["Vertical air motion · 100 m AGL"] = (at_height(w, centers, 100) * 100, "cm/s", None)
        products["Terrain elevation"] = (terrain * M_TO_FT, "ft MSL", None)
        return products

    pressure = field("PSFC")
    temp = field("T2")
    mixing_ratio = np.maximum(field("Q2"), 0.0)
    virtual_temp = temp * (1 + 0.61 * mixing_ratio)
    density = pressure / (287.05 * virtual_temp)
    buoyancy_flux = GRAVITY / density * (field("HFX") / (1004.0 * temp)
                                         + 0.61 * field("QFX"))
    wstar = np.cbrt(np.maximum(buoyancy_flux * depth, 0.0))

    # Upper crossing of the normalized empirical dry thermal profile.
    sink = 225 / MS_TO_FPM
    peak = 1 / 4.4
    def shape(z):
        return np.cbrt(z) * (1 - 1.1 * z)

    low = np.full_like(depth, peak)
    high = np.full_like(depth, 1 / 1.1)
    for _ in range(18):
        mid = (low + high) / 2
        above = wstar * shape(mid) / shape(peak) >= sink
        low = np.where(above, mid, low)
        high = np.where(above, high, mid)
    hcrit = terrain + np.where(wstar >= sink, (low + high) / 2 * depth, 0.0)

    thickness = np.maximum(np.minimum(interfaces[1:], depth)
                           - np.maximum(interfaces[:-1], 0.0), 0.0)
    sampled_depth = thickness.sum(axis=0)

    def mean(values):
        return np.divide((values * thickness).sum(axis=0), sampled_depth,
                         out=values[0].copy(), where=sampled_depth > 0)

    average = mean(u), mean(v)
    top = at_height(u, centers, depth), at_height(v, centers, depth)
    shear = np.hypot(top[0] - ue, top[1] - vn)

    masked_w = np.where((centers >= 0) & (centers <= depth), w, 0.0)
    extreme_w = np.take_along_axis(masked_w, np.abs(masked_w).argmax(axis=0)[None],
                                  axis=0)[0]

    def lcl(q):
        vapor_hpa = np.maximum(pressure * q / (0.622 + q) / 100, 0.001)
        log_e = np.log(vapor_hpa / 6.112)
        dewpoint = np.minimum(243.5 * log_e / (17.67 - log_e) + 273.15, temp)
        parcel_temp = 56 + 1 / (1 / (dewpoint - 56) + np.log(temp / dewpoint) / 800)
        return np.maximum(1004.0 / GRAVITY * (temp - parcel_temp), 0.0)

    cu_base = lcl(mixing_ratio)
    od_base = lcl(np.maximum(mean(field("QVAPOR")), 0.0))
    return {
        "W* · dry thermal velocity": (wstar * MS_TO_FPM, "ft/min", None),
        "Hcrit · estimate": (hcrit * M_TO_FT, "ft MSL", None),
        "Boundary layer top": ((terrain + depth) * M_TO_FT, "ft MSL", None),
        "Boundary layer depth": (depth * M_TO_FT, "ft AGL", None),
        "Surface wind · 10 m AGL": surface_wind,
        "Boundary layer mean wind": (np.hypot(*average) * MS_TO_KT, "kt", average),
        "Boundary layer top wind": (np.hypot(*top) * MS_TO_KT, "kt", top),
        "Boundary layer wind shear": (shear * MS_TO_KT, "kt", None),
        "Boundary layer max up/down": (extreme_w * 100, "cm/s", None),
        "Cumulus cloud base · surface LCL": (
            np.where(depth > cu_base, (terrain + cu_base) * M_TO_FT, np.nan), "ft MSL", None),
        "Cumulus potential": ((depth - cu_base) * M_TO_FT, "ft", None),
        "Overdevelopment potential · estimate": ((depth - od_base) * M_TO_FT, "ft", None),
    }


def frame_inventory(path, domain):
    candidates = sorted(p for p in path.rglob(f"wrfout_{domain}_*")
                        if p.is_file() and p.suffix in {"", ".nc", ".nc4"})
    frames = {}
    for file in candidates:
        with Dataset(file) as nc:
            times = chartostring(nc["Times"][:])
            for index, value in enumerate(np.atleast_1d(times)):
                if isinstance(value, bytes):
                    value = value.decode("ascii")
                valid = datetime.strptime(str(value).strip(), "%Y-%m-%d_%H:%M:%S")
                if valid in frames:
                    raise ValueError(f"Multiple histories for {domain} at {valid}. Select one run directory.")
                frames[valid] = (file, index)
    if not frames:
        raise ValueError(f"No wrfout_{domain} history beneath {path}")
    return frames


def sectional_image(path, lon, lat, size=700):
    try:
        import rasterio
        from rasterio.enums import Resampling
        from rasterio.transform import from_bounds
        from rasterio.vrt import WarpedVRT
    except ImportError as error:
        raise ValueError("Install rasterio to use a sectional GeoTIFF") from error

    west, east, south, north = lon.min(), lon.max(), lat.min(), lat.max()
    with rasterio.open(path) as source:
        try:
            palette = source.colormap(1)
        except ValueError:
            palette = None
        transform = from_bounds(west, south, east, north, size, size)
        with WarpedVRT(source, crs="EPSG:4326", transform=transform,
                       width=size, height=size, resampling=Resampling.nearest) as view:
            image = view.read((1, 2, 3)).transpose(1, 2, 0) if source.count >= 3 else view.read(1)
    if palette:
        colors = np.zeros((max(palette) + 1, 4), dtype=np.uint8)
        for value, color in palette.items():
            colors[value] = color
        image = colors[image]
    return image, (west, east, south, north)


def draw(path, domain, valid, lon, lat, terrain, products, sectional, site=SITES["ed-levin"]):
    boundaries = {
        "ft/min": np.arange(0, 551, 50),
        "ft MSL": np.arange(0, 10501, 1000),
        "ft AGL": np.arange(0, 6501, 500),
        "kt": np.arange(0, 36, 3),
        "cm/s": [-200, -100, -50, -25, -10, 0, 10, 25, 50, 100, 200],
        "ft": np.arange(-4000, 4500, 500),
    }
    rows = (len(products) + 2) // 3
    fig, axes = plt.subplots(rows, 3, figsize=(14, 3.3 * rows), layout="constrained")
    step = max(1, min(lon.shape) // 14)
    skip = np.s_[::step, ::step]
    base = sectional_image(sectional, lon, lat) if sectional else None
    for ax, (name, (value, units, wind)) in zip(axes.flat, products.items()):
        colors = plt.get_cmap("RdBu_r" if units in ("ft", "cm/s") else "turbo")
        levels = boundaries[units]
        if base:
            ax.imshow(base[0], extent=base[1], origin="upper", zorder=0)
        plot = ax.pcolormesh(lon, lat, np.ma.masked_invalid(value), shading="nearest",
                             cmap=colors, norm=BoundaryNorm(levels, colors.N),
                             alpha=0.60 if base else 1.0)
        if base is None and np.ptp(terrain) > 25:
            ax.contour(lon, lat, terrain, levels=8, colors="black", linewidths=0.35, alpha=0.45)
        if wind:
            ax.barbs(lon[skip], lat[skip], wind[0][skip] * MS_TO_KT,
                     wind[1][skip] * MS_TO_KT, length=3.8, linewidth=0.4)
        ax.plot(site.lon, site.lat, "o", markersize=4, color="white", markeredgecolor="black")
        ax.set_aspect(1 / np.cos(np.deg2rad(lat.mean())))
        ax.set_title(name, fontsize=10, loc="left")
        ax.tick_params(labelsize=7)
        fig.colorbar(plot, ax=ax, shrink=0.74, label=units, extend="both")
    fig.suptitle(f"{site.name} · {domain} · {valid:%Y-%m-%d %H:%M} UTC", fontsize=16)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=140)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path, help="one forecast run directory")
    parser.add_argument("--domain", required=True, choices=("d01", "d02", "d03", "d04"))
    parser.add_argument("--dx", type=float, help="expected grid spacing in metres")
    parser.add_argument("--lead", type=int, help="lead in minutes to plot (default: last)")
    parser.add_argument("--min-lead", type=int, default=0, help="minimum last lead in minutes")
    parser.add_argument("--sectional", type=Path, help="optional FAA sectional GeoTIFF")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--site", choices=SITES, default="ed-levin")
    args = parser.parse_args()
    site = SITES[args.site]
    try:
        frames = frame_inventory(args.history, args.domain)
        first, last = min(frames), max(frames)
        lead = (last - first).total_seconds() / 60
        if lead < args.min_lead:
            raise ValueError(f"Last output lead {lead:g} min is below {args.min_lead} min")
        valid = last if args.lead is None else first + timedelta(minutes=args.lead)
        if valid not in frames:
            raise ValueError(f"No history frame at lead {args.lead} min")
        file, index = frames[valid]
        with Dataset(file) as nc:
            dx = float(nc.getncattr("DX"))
            if args.dx and not np.isclose(dx, args.dx):
                raise ValueError(f"DX={dx:g} m, expected {args.dx:g} m")
            lat, lon, terrain = (read(nc, name, index) for name in ("XLAT", "XLONG", "HGT"))
            if not (lat.min() < site.lat < lat.max() and lon.min() < site.lon < lon.max()):
                raise ValueError(f"{site.name} is outside the history grid")
            products = diagnostics(nc, index, lat, lon, terrain)
        draw(args.out, args.domain, valid, lon, lat, terrain, products, args.sectional, site)
    except (ValueError, KeyError, OSError) as error:
        parser.exit(1, f"rasp_plot: {error}\n")
    print(f"{args.domain} DX={dx:g} m, {lon.shape[1]}×{lon.shape[0]}, "
          f"{len(frames)} frames, final lead {lead:g} min → {args.out}")


if __name__ == "__main__":
    main()
