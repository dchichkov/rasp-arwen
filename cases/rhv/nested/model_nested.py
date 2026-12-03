"""Apply the RHV material fractions in the model's static preparation path."""
from hashlib import sha256
from pathlib import Path

import numpy as np
from scipy.ndimage import distance_transform_edt, label

MODIS = (5,7,10,10,16,21,13,13,13,10,13,12,11,15,7)
REFLECTANCE = (.14,.22,.23,.23,.23,.08,.30,.08,.16,.23,.15,.20,.14,.70,.22)


def categories(frac, ocean):
    luf=np.zeros((21,*ocean.shape),dtype=np.float64)
    for index,(modis,plane) in enumerate(zip(MODIS,frac,strict=True)):
        if index==5:
            luf[16]=np.where(ocean,plane,0)
            luf[20]=np.where(ocean,0,plane)
        else:
            luf[modis-1]+=plane
    return np.clip(luf,0,1)


def material_albedo(frac):
    return np.where(frac[5]>=.5,.08,np.einsum('c,cyx->yx',REFLECTANCE,frac))


def prescribed_surface(fields,grid,domain_id,detail):
    from gpuwm.static.build import landmask_from_landusef, lu_index_from_landusef
    path=Path(__file__).with_name('rhv_nested_input.npz')
    domain=f'd{int(domain_id):02d}'
    with np.load(path) as source:
        for axis,pts in zip(('lat','lon'),grid.latlon_mass(),strict=True):
            ref=source[domain+'_'+axis]
            if pts.shape!=ref.shape or not np.allclose(ref,pts,atol=2e-5,rtol=0):
                raise ValueError(f'RHV input mismatch on {domain} {axis}')
        frac=source[domain+'_fractions'].astype(float)
        terrain=source['d04_terrain'].astype(float) if domain=='d04' else fields['HGT_M']
    if not np.all(np.isfinite(frac)) or np.any(frac<0) or not np.allclose(frac.sum(axis=0),1,atol=.00001,rtol=0):
        raise ValueError(f'Invalid material fractions on {domain}')
    frac /= frac.sum(axis=0)
    f={k:np.array(v,copy=True) for k,v in fields.items()}
    old_water=f['LANDMASK']<.5
    # Preserve the saltwater identity of the Bay and Pacific. Require an
    # edge-connected water body and a WPS ocean seed. Interior ponds are lakes.
    bodies,_=label(frac[5]>=.5)
    edge=np.unique(np.concatenate([bodies[0],bodies[-1],bodies[:,0],bodies[:,-1]]))
    marine=np.intersect1d(edge[edge>0],np.unique(bodies[f['LU_INDEX']==17]))
    ocean=np.isin(bodies,marine)
    if np.any(ocean):
        nearest=distance_transform_edt(bodies==0,return_distances=False,return_indices=True)
        ocean=ocean[tuple(nearest)]
    luf=categories(frac,ocean)
    f['LANDUSEF'][:]=0
    f['LANDUSEF'][:21]=luf
    land=landmask_from_landusef(luf,iswater=17,islake=21)
    f['LU_INDEX']=lu_index_from_landusef(luf,land,iswater=17,islake=21)
    f['LANDMASK']=land
    water=land<.5
    new_land=old_water&~water
    if new_land.any():
        nearest=distance_transform_edt(old_water,return_distances=False,return_indices=True)
        iy,ix=nearest[:,new_land]
        for k in ('SOILCTOP','SOILCBOT','SCT_DOM','SCB_DOM','SOILTEMP','GREENFRAC','LAI12M','SNOALB'):
            f[k][...,new_land]=f[k][...,iy,ix]
    f['HGT_M']=terrain
    for k,dom in (('SOILCTOP','SCT_DOM'),('SOILCBOT','SCB_DOM')):
        f[k][:,water]=0
        f[k][13,water]=1
        f[dom][water]=14
    for k in ('GREENFRAC','LAI12M','SNOALB','SOILTEMP'):
        f[k][...,water]=0
    f['TMN']=np.where(water,0,f['SOILTEMP']-.0065*terrain)
    f['ALBEDO12M'][:]=100*material_albedo(frac)
    detail['rhv_surface']={'grid':domain,'source_sha256':sha256(path.read_bytes()).hexdigest(),
                           'saltwater_cells':int(np.sum(water&ocean)), 'lake_cells':int(np.sum(water&~ocean))}
    print(f"[rhv.surface] {domain} applied {water.size} model cells: {detail['rhv_surface']}",flush=True)
    return f
