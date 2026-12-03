"""Make the verified launch case the default and keep existing Ed Levin replay URLs."""
import argparse
import json
from pathlib import Path
import shutil

import os


def promote(viewer, forecast):
    release=json.loads((forecast/'manifest.json').read_text())
    if len(release.get('waypoints',[]))!=6 or not release.get('modelSurface'):
        raise ValueError('Missing launch markers or verified model fractions')
    if len(json.loads((forecast/'surface-verification.json').read_text()))!=4:
        raise ValueError('All four forecast grids must pass the surface checks')
    frontend=Path(__file__).resolve().parents[2]/'viewer'
    for name in ('10m','parent30','parent30-plus15','.'):
        site=viewer/name
        path=site/'manifest.json'
        if not path.is_file():
            continue
        m=json.loads(path.read_text())
        target=os.path.relpath(forecast,site)+'/'
        m['updatedForecast']=target+'?extent=sites&basemap=cover'
        if site==viewer:
            m['defaultForecast']=target
        for asset in frontend.iterdir():
            if asset.suffix in ('.css','.js','.html'):
                shutil.copyfile(asset,site/asset.name)
        tmp=path.with_suffix('.tmp')
        tmp.write_text(json.dumps(m,indent=2)+'\n')
        tmp.replace(path)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('viewer',type=Path)
    p.add_argument('forecast',type=Path)
    a=p.parse_args()
    promote(a.viewer,a.forecast)
