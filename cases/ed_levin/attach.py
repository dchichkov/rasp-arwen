"""Register the club's waypoints on the forecast history and publish verified materials."""
import argparse
import json
from pathlib import Path
import sys

from netCDF4 import Dataset
import numpy as np
from scipy.interpolate import RegularGridInterpolator
from scipy.optimize import root

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'rhv'))
from attach_layers import regional_layers
from nested_layers import attach_nested


def landmarks(history,manifest):
    catalog=json.loads(Path(__file__).with_name('sites.json').read_text())
    points=[dict(p,cells={}) for p in catalog['points']]
    for domain in manifest['domains']:
        key=domain['id']
        file=history.with_name(history.name.replace('wrfout_d04_',f'wrfout_{key}_'))
        with Dataset(file) as d:
            lat,lon=(np.asarray(d[k][0],dtype='f8') for k in ('XLAT','XLONG'))
        ny,nx=lat.shape
        if (ny,nx)!=(domain['ny'],domain['nx']):raise ValueError('Terrain size mismatch')
        interpolator=RegularGridInterpolator((np.arange(ny),np.arange(nx)),np.stack([lat,lon],axis=-1),bounds_error=False,fill_value=None)
        for p in points:
            coord=np.array([p['lat'],p['lon']])
            distance=(lat-coord[0])**2+((lon-coord[1])*np.cos(np.deg2rad(coord[0])))**2
            start=np.unravel_index(np.argmin(distance),distance.shape)
            result=root(lambda yx:interpolator(yx)[0]-coord,start)
            j,i=result.x
            if 0<=i<nx-1 and 0<=j<ny-1:
                if abs(interpolator(result.x)[0]-coord).max()>1e-7:raise ValueError(p['name']+' failed to register')
                p['cells'][key]=[i,j]
    manifest['waypoints']=points
    manifest['waypointSources']=catalog['maps']
    d=next(d for d in manifest['domains'] if d['id']=='d03')
    positions=np.array([(np.array(p['cells']['d03'])-d['launch'])*d['dx']/1000 for p in points])
    x,y=(positions.max(axis=0)+positions.min(axis=0))/2
    manifest['sitesCamera']=dict(x=x,y=y,span=16,az=-.30,pitch=1.12)
    manifest['flowLabel']='Open 1 m launch airflow'


def attach(history,assets,site,markers_only=False):
    path=site/'manifest.json';m=json.loads(path.read_text())
    if not markers_only:
        regional_layers(history,assets,site,m)
        attach_nested(history,assets/'nested-input.npz',site,m)
    landmarks(history,m)
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(m,indent=2)+'\n');tmp.replace(path)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('history','assets','site'):p.add_argument(k,type=Path)
    p.add_argument('--markers-only',action='store_true');a=p.parse_args();attach(a.history,a.assets,a.site,a.markers_only)
