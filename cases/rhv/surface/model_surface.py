"""Prescribed RHV shortwave/land-cover sensitivity for the 10 m child only."""
from hashlib import sha256
from pathlib import Path
import numpy as np

# Grass, mixed forest, shrub and bare soil use winter MODIS LANDUSE.TBL values.
# Roof and street use URBPARM_LCZ.TBL ALBR and ALBG. Other paved surfaces have
# unknown composition; 0.16 is an explicit sensitivity assumption.
MODIS = (5, 7, 10, 10, 16, 21, 13, 13, 13)
REFLECTANCE = (.14, .22, .23, .23, .23, .08, .30, .08, .16)


def prescribed_surface(fields, grid, domain_id, detail):
    if int(domain_id) != 4:
        return fields
    from gpuwm.static.build import landmask_from_landusef, lu_index_from_landusef
    path = Path(__file__).with_name("rhv_surface_input.npz")
    with np.load(path) as data:
        lat, lon = grid.latlon_mass()
        if not all(a.shape==b.shape and np.allclose(a,b,rtol=0,atol=2e-5)
                   for a,b in ((data["lat"],lat),(data["lon"],lon))):
            raise ValueError("RHV surface input does not match this domain")
        frac = data["fractions"].astype(float)
        if np.any(frac<0) or not np.allclose(frac.sum(axis=0),1,rtol=0,atol=.001):
            raise ValueError("Invalid RHV land-cover fractions")
        terrain = data["terrain"].astype(float)
    frac /= frac.sum(axis=0)
    f = {k: np.array(v,copy=True) for k,v in fields.items()}
    luf = f["LANDUSEF"]; luf[:] = 0
    for modis, plane in zip(MODIS,frac,strict=True):
        luf[modis-1] += plane
    land = landmask_from_landusef(luf, iswater=17, islake=21)
    f["LU_INDEX"] = lu_index_from_landusef(luf,land,iswater=17,islake=21)
    f["LANDMASK"] = land
    water = land < .5
    f["HGT_M"] = terrain
    for key, dominant in (("SOILCTOP","SCT_DOM"),("SOILCBOT","SCB_DOM")):
        f[key][:,water]=0
        f[key][13,water]=1  # STATSGO category 14, water
        f[dominant][water]=14
    # Use WPS water masks/fills; the actual lake skin temperature comes from forcing.
    f["GREENFRAC"][:,water]=0
    f["LAI12M"][:,water]=0
    f["SNOALB"][water]=0
    f["SOILTEMP"][water]=0
    f["TMN"] = np.where(water,0,f["SOILTEMP"]-.0065*terrain)
    albedo=np.einsum("c,cyx->yx",REFLECTANCE,frac)
    albedo[water]=.08
    f["ALBEDO12M"][:]=100*albedo
    detail["rhv_surface"] = {"city_source_year":2012,"source_sha256":sha256(path.read_bytes()).hexdigest(),
                             "terrain_source":"USGS 1 m Santa Clara 2020 bare-earth DEM; cell mean",
                             "reflectance":list(REFLECTANCE),"landcover_modis":list(MODIS),
                             "water_cells":int(water.sum())}
    return f
