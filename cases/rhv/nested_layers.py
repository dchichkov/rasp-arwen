"""Check the applied model inputs and export the same cell fractions for WebGL."""
import json
from hashlib import sha256

from netCDF4 import Dataset
import numpy as np
from PIL import Image

from nested.model_nested import MODIS, categories, material_albedo


def attach_nested(history, path, site, manifest):
    legend=sorted(manifest['coverLegend'],key=lambda item:item['id'])
    ids=np.array([c['id'] for c in legend])-1
    palette=np.array([list(bytes.fromhex(c['color'][1:])) for c in legend])
    summary={}
    output='model-surface-fractions.nc'
    with np.load(path) as inputs, Dataset(site/output,'w') as ds:
        ds.title=manifest.get('site',{}).get('name','RHV')+' surface material fractions applied to the ArWen forecast'
        ds.input_sha256=sha256(path.read_bytes()).hexdigest()
        ds.sources='City of San José 2012 land cover and ESA WorldCover 2021 v200'
        ds.createDimension('material',len(legend))
        ds.createVariable('material_name',str,('material',))[:]=np.array([c['name'] for c in legend],dtype=object)
        for d in manifest['domains']:
            key=d['id']
            frac=inputs[key+'_fractions']
            file=history.with_name(history.name.replace('wrfout_d04_',f'wrfout_{key}_'))
            with Dataset(file) as wrf:
                lat,lon,ground,mask,lu,albedo=(np.array(wrf[k][0]) for k in ('XLAT','XLONG','HGT','LANDMASK','LU_INDEX','ALBBCK'))
                if not np.array_equal(lat,inputs[key+'_lat']) or not np.array_equal(lon,inputs[key+'_lon']):
                    raise ValueError(f'{key} coordinates differ')
                terrain=np.fromfile(site/f'{key}-terrain.bin',dtype='<f4').reshape(d['ny'],d['nx'],3)
                if not np.array_equal(ground,terrain[:,:,0]):
                    raise ValueError(f'{key} viewed ground differs from ArWen')
                luf=categories(frac,lu==17)
                dominant=np.argmax(luf[:16],axis=0)+1
                water=frac[5]>=.5
                error=float(np.max(np.abs(albedo-material_albedo(frac))))
                if error>.001 or not np.array_equal(mask<.5,water) or not np.array_equal(lu[~water],dominant[~water]) or not np.isin(lu[water],[17,21]).all():
                    raise ValueError(f'{key} history mismatch: albedo max {error}, water {np.sum((mask<.5)!=water)}, dominant {np.sum(lu[~water]!=dominant[~water])}')
                if 'LANDUSEF' in wrf.variables:
                    stored=np.asarray(wrf['LANDUSEF'][0])
                    # Shoreline water can occupy both lake and ocean classes in the source.
                    if not np.allclose(stored[:16],luf[:16],atol=.00001) or not np.allclose(stored[16]+stored[20],frac[5],atol=.00001):
                        raise ValueError(f'{key} LANDUSEF mismatch')
            # The forecast histories omit LANDUSEF in the standard configuration.
            # Read the exact static artifact supplied to this run as well.
            statics=history.parents[2]/'hrrr-hierarchy/hierarchy-artifacts/domains'/key/'native-static.npz'
            with np.load(statics) as fields:
                stored=fields['LANDUSEF']
                expected=categories(frac,np.zeros(water.shape,dtype=bool))
                combined=stored[:21].copy()
                combined[20]+=combined[16]
                combined[16]=0
                lu_error=float(np.max(np.abs(combined-expected)))
                if lu_error>1e-5:raise ValueError(f'{key} prepared LANDUSEF mismatch {lu_error}')
            visible=frac[ids]
            if not np.allclose(visible.sum(axis=0),1,atol=1e-5,rtol=0):
                raise ValueError(f'{key} missing legend entries')
            # Row zero is the southernmost model row. Native grid UVs follow the same convention.
            rgb=np.rint(np.einsum('cyx,cp->yxp',visible,palette)).astype('u1')
            Image.fromarray(rgb).save(site/f'{key}-model-cover.png')
            visible.transpose(1,2,0).astype('<f4').tofile(site/f'{key}-material.bin')
            d.update(sourceCover=d['cover'],cover=f'{key}-model-cover.png',materialFractions=f'{key}-material.bin')
            g=ds.createGroup(key)
            g.grid_spacing_m=d['dx']
            g.createDimension('y',d['ny']);g.createDimension('x',d['nx'])
            g.createVariable('fraction','f4',('material','y','x'),zlib=True)[:]=visible
            for name,values in [('latitude',lat),('longitude',lon),('background_albedo',albedo),('dominant_modis_class',lu),('land_mask',mask)]:
                g.createVariable(name,'f4',('y','x'),zlib=True)[:]=values
            summary[key]=dict(cells=mask.size,waterCells=int(water.sum()),maxAlbedoError=error,maxLandUseFractionError=lu_error)
    manifest['coverLegend']=legend
    manifest['modelSurface']=output
    manifest['coverTitle']='Model surface fractions'
    manifest['coverUsage']='Each cell blends its material colors by area. Click the map for its fractions. ArWen uses their weighted background albedo and a dominant land-use class.'
    manifest['coverCredit']='San José 2012 · ESA WorldCover 2021 v200 (CC BY 4.0)'
    (site/'surface-verification.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary),flush=True)
