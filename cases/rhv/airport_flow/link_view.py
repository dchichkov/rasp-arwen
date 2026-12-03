"""Link a verified one-metre calculation from its matching ArWen forecast export."""
import argparse
import json
import os
from pathlib import Path
import shutil


def link(parent,flow):
    source=json.loads((flow/'manifest.json').read_text())
    path=parent/'manifest.json'
    manifest=json.loads(path.read_text())
    if manifest['source']!=source['parentRun']:
        raise ValueError('The selected forecast did not drive this airfield calculation')
    if len(source['states'])<2:raise ValueError('Airfield output has no replay')
    for name in ('index.html','viewer.js','render.js','waypoints.js','viewer.css'):
        shutil.copyfile(Path(__file__).resolve().parents[3]/'viewer'/name,parent/name)
    manifest['airportFlow']=os.path.relpath(flow,parent)+'/'
    patch=next(d for d in manifest['domains'] if d['id']=='d04')
    x,y=source['origin'][:2];nx,ny=source['shape'][:2]
    origin=[x-(patch['launch'][0]+.5)*patch['dx'],y-(patch['launch'][1]+.5)*patch['dx']]
    manifest['airportFlowBoundsKm']=[origin[0]/1000,origin[1]/1000,(origin[0]+nx)/1000,(origin[1]+ny)/1000]
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(manifest,indent=2)+'\n');tmp.replace(path)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('parent',type=Path);p.add_argument('flow',type=Path)
    a=p.parse_args();link(a.parent,a.flow)
