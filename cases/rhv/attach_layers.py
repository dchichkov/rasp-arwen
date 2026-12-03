"""Attach registered RHV map layers only after verifying the rendered ground against WRF."""
import argparse
import json
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile

from surface.model_surface import REFLECTANCE
from netCDF4 import Dataset
import numpy as np


def regional_layers(history, assets, site, manifest):
    path = assets/"regional-cover.json"
    if not path.is_file():
        return
    regional = json.loads(path.read_text())
    for dom in manifest["domains"]:
        domain = dom["id"]
        if domain not in regional["domains"]:
            continue
        with Dataset(history.with_name(history.name.replace("wrfout_d04_",f"wrfout_{domain}_"))) as wrf:
            lon,lat = (np.asarray(wrf[k][0]) for k in ("XLONG","XLAT"))
        limits = [lon.min(),lat.min(),lon.max(),lat.max()]
        if not np.allclose(limits,regional["domains"][domain]["bounds"],atol=2e-5,rtol=0):
            raise ValueError(f"Regional raster bounds do not match {domain}")
        name = f"{domain}-surface-cover.png"
        shutil.copyfile(assets/name,site/name)
        dom["cover"] = name
    shutil.copyfile(path,site/path.name)
    manifest["coverLegend"] = regional["legend"]
    manifest["coverTitle"] = "San José 2012 · ESA WorldCover 2021"
    manifest["coverCredit"] = regional["credit"]


def attach(history, assets, site, nested_input=None):
    p=site/"manifest.json"
    manifest=json.loads(p.read_text())
    dom=next(d for d in manifest["domains"] if d["id"]=="d04")
    with np.load(assets/"surface-input.npz") as source, Dataset(history) as wrf:
        for key, name in (("lat","XLAT"),("lon","XLONG")):
            if not np.allclose(source[key],wrf[name][0],rtol=0,atol=2e-5):
                raise ValueError("Land cover and forecast coordinates differ")
        hgt=np.asarray(wrf["HGT"][0],dtype="<f4")
        render=np.fromfile(site/"d04-terrain.bin",dtype="<f4").reshape(dom["ny"],dom["nx"],3)
        if not np.array_equal(hgt,render[:,:,0]):
            raise ValueError("Viewer terrain differs from solver HGT")
        # Tell users exactly which experiment they are viewing.
        albedo=np.asarray(wrf["ALBBCK"][0])
        if np.unique(wrf["LU_INDEX"][0]).size==1:
            usage="Reference map. This forecast uses the coarse urban land class."
        else:
            frac=source["fractions"].astype(float)
            frac/=frac.sum(axis=0)
            expected=np.einsum("c,cyx->yx",REFLECTANCE,frac)
            water=frac[5]>=.5
            expected[water]=.08
            # Validation uses model history, before a map may claim coupling.
            if not np.allclose(albedo,expected,atol=.001,rtol=0):
                raise ValueError("WRF background albedo differs from material inputs")
            if not np.array_equal(wrf["LANDMASK"][0]<.5,water):
                raise ValueError("WRF water mask differs from material input")
            usage="The 10 m airport forecast uses these classes for land use and prescribed albedo. The 100 m, 500 m and 1.5 km grids show the source map for reference."
    legend=json.loads((assets/"surface-cover.json").read_text())
    for filename in ("buildings.bin","surface-cover.png","surface-cover.json","lidar-source.json"):
        shutil.copyfile(assets/filename,site/filename)
    dom["cover"]="surface-cover.png"
    manifest.update(buildings="buildings.bin",inspectionDomain="d04",coverLegend=legend["legend"],coverUsage=usage)
    regional_layers(history,assets,site,manifest)
    if nested_input is not None:
        from nested_layers import attach_nested
        attach_nested(history,nested_input,site,manifest)
    flow=site.parent/"airport-flow"/"manifest.json"
    if flow.is_file() and json.loads(flow.read_text()).get("parentRun")!=manifest["source"]:
        manifest["airportFlowComparison"]="../airport-flow/"
    manifest.pop("survey",None)
    for filename in Path(__file__).resolve().parents[2].joinpath("viewer").iterdir():
        if filename.is_file():shutil.copyfile(filename,site/filename.name)
    with NamedTemporaryFile("w",dir=site,delete=False) as f:
        json.dump(manifest,f,indent=2);f.write("\n")
    tmp=Path(f.name);tmp.chmod(0o644);tmp.replace(p)
    print(f"Verified {hgt.size:,} inner terrain values. {manifest['coverUsage']}")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("history","assets","site"):p.add_argument(k,type=Path)
    p.add_argument("--nested-input",type=Path)
    a=p.parse_args(); attach(a.history,a.assets,a.site,a.nested_input)
