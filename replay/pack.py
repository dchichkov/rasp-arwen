"""Pack a native 10 m capture and index its actual NetCDF-4 frame chunks for HTTP."""
import argparse
import ctypes as C
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import zlib

import netCDF4
import numpy as np
from scipy.ndimage import uniform_filter

HEIGHTS = [50,75,100,150,200,300,500,750,1000,1500,2000,3000,4500,6000]


def index_chunks(path, count, variable="sigma_w"):
    """Read allocated chunk locations through netCDF4's own HDF5 library."""
    lib = C.CDLL(netCDF4._netCDF4.__file__)
    hid, size, ui = C.c_int64, C.c_uint64, C.c_uint
    def bind(name, args, result):
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = args, result
        return fn
    fopen = bind('H5Fopen',[C.c_char_p,ui,hid],hid)
    dopen = bind('H5Dopen2',[hid,C.c_char_p,hid],hid)
    info = bind('H5Dget_chunk_info_by_coord',[hid,C.POINTER(size),C.POINTER(ui),C.POINTER(size),C.POINTER(size)],C.c_int)
    fclose = bind('H5Fclose',[hid],C.c_int)
    dclose = bind('H5Dclose',[hid],C.c_int)
    f = fopen(bytes(path),0,0)
    if f<0: raise ValueError("Cannot index NetCDF file")
    try:
        d = dopen(f,variable.encode('ascii'),0)
        if d<0: raise ValueError(f"Missing {variable}")
        try:
            for i in range(count):
                mask, offset, length = ui(), size(), size()
                ok = info(d,(size*4)(i,0,0,0),C.byref(mask),C.byref(offset),C.byref(length))
                if ok<0 or mask.value or not length.value: raise ValueError(f"Unallocated or unfiltered chunk {i}")
                yield [offset.value,length.value]
        finally: dclose(d)
    finally: fclose(f)


def endpoint_codes(path, field="turbulence"):
    """Independent CPU reconstruction from the ordinary history writer."""
    with netCDF4.Dataset(path) as n:
        n.set_auto_mask(False)
        ph,base,ground,wind=[n[k][0].astype('f8') for k in ('PH','PHB','HGT','W')]
    z=(ph+base)/9.81-ground
    weight=uniform_filter(np.ones(ground.shape),size=5,mode='constant')
    def mean(a):
        return uniform_filter(a,size=5,mode='constant') / weight
    planes=[]
    for height in np.asarray(HEIGHTS)*.3048:
        upper=(z<height).sum(axis=0)[None]
        if upper.min()<1 or upper.max()>=len(z): raise ValueError("Unbracketed height")
        def select(a,k):
            return np.take_along_axis(a,k,axis=0)[0]
        lower=upper-1
        f=(height-select(z,lower))/(select(z,upper)-select(z,lower))
        w=select(wind,lower)*(1-f)+select(wind,upper)*f
        field_ms=w if field=="lift-sink" else np.sqrt(np.maximum(mean(w*w)-mean(w)**2,0))
        planes.append((np.rint(field_ms*(60/.3048)).astype('i4')+2)//5)
    return np.stack(planes)


def pack(scratch, run, site, field="turbulence", start_second=None, duration=60, allow_missing_final_history=False):
    signed=field=="lift-sink"
    variable="w_agl" if signed else "sigma_w"
    directory="replay-lift-sink" if signed else "replay"
    channel=0 if signed else 2
    if duration < 1: raise ValueError("Replay duration must be positive")
    frames = sorted(scratch.glob('*.npy'), key=lambda p: int(p.stem))
    if start_second is not None:
        first_step = 20*start_second
        frames = [p for p in frames if first_step <= int(p.stem) <= first_step + 20*duration]
    steps = [int(p.stem) for p in frames]
    if len(steps)!=20*duration+1 or steps != list(range(steps[0],steps[0]+len(steps))):
        raise ValueError(f"Expected a continuous {duration}-second sequence at 20 Hz")
    parent = json.loads((site/'manifest.json').read_text())
    if parent['heightsFt']!=HEIGHTS: raise ValueError("Viewer heights differ")
    reference = sorted(p for p in run.rglob('wrfout_d04_*') if p.parent.name=='wrfout')
    if not reference: raise ValueError("Missing d04 history")
    times = [datetime.strptime(p.name[-19:],'%Y-%m-%d_%H_%M_%S').replace(tzinfo=timezone.utc) for p in reference]
    viewer_times = [datetime.fromisoformat(t.replace('Z','+00:00')) for t in parent['times']]
    if any(t not in times for t in viewer_times): raise ValueError("Viewer time missing from model history")
    first_root = min(p for p in run.rglob('wrfout_d01_*') if p.parent.name=='wrfout')
    with netCDF4.Dataset(first_root) as src:
        model_start = datetime.strptime(src['XTIME'].units, 'minutes since %Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
    endpoints = [model_start+timedelta(seconds=step/20) for step in (steps[0],steps[-1])]
    required=endpoints[:1] if allow_missing_final_history else endpoints
    if any(t not in viewer_times for t in required): raise ValueError("Capture endpoints must have matching d04 histories")
    with netCDF4.Dataset(reference[times.index(viewer_times[0])]) as src:
        lat,lon,terrain = [src[key][0].filled(0) for key in ('XLAT','XLONG','HGT')]
    domain=next(d for d in parent['domains'] if d['id']=='d04')
    ny,nx=domain['ny'],domain['nx']
    shape=(len(HEIGHTS),ny,nx)
    if not np.array_equal(terrain,np.fromfile(site/'d04-terrain.bin','<f4').reshape(ny,nx,3)[:,:,0]):
        raise ValueError("The viewer terrain differs from the capture")
    width = max(np.load(p,mmap_mode='r').dtype.itemsize for p in frames)
    if width not in (1,2): raise ValueError("Unsupported packing width")
    with TemporaryDirectory(dir=site) as tmp:
        folder = Path(tmp)/directory
        folder.mkdir()
        path = folder/f'{field}.nc'
        dtype=np.dtype(f'<{"i" if signed else "u"}{width}')
        shuffle=width==2
        with netCDF4.Dataset(path,'w') as nc:
            for dim,n in [('time',len(frames)),('height',len(HEIGHTS)),('y',ny),('x',nx)]: nc.createDimension(dim,n)
            nc.source=run.name
            site_name = parent.get("site", {}).get("name", "Ed Levin")
            nc.title=f'{site_name} 10 m native-step {field} replay'
            t=nc.createVariable('time','f8',('time',))
            t.units='seconds since '+model_start.strftime('%Y-%m-%d %H:%M:%S UTC')
            t[:]=np.asarray(steps)/20
            h=nc.createVariable('height','i2',('height',))
            h.units='ft'; h.positive='up'; h.long_name='height above model terrain'; h[:]=HEIGHTS
            for key,arr,unit in [('latitude',lat,'degrees_north'),('longitude',lon,'degrees_east'),('terrain_height',terrain,'m')]:
                v=nc.createVariable(key,'f4',('y','x'),zlib=True,complevel=4)
                v.units=unit; v[:]=arr
            # Each timestep is an independent zlib stream with standard HDF5 byte shuffle for shorts.
            v=nc.createVariable(variable,dtype,('time','height','y','x'),zlib=True,shuffle=shuffle,
                                complevel=4,chunksizes=(1,*shape),endian='little',fill_value=False)
            v.units='ft min-1'; v.scale_factor=np.float32(5); v.coordinates='latitude longitude'
            v.long_name='Upward air velocity at fixed AGL' if signed else 'Spatial standard deviation of vertical wind in a 5 by 5 cell neighborhood at fixed AGL'
            v.set_auto_maskandscale(False)
            for i,p in enumerate(frames):
                a=np.load(p)
                if a.shape!=shape or a.dtype.kind!=dtype.kind or a.dtype.itemsize not in (1,2): raise ValueError(p)
                v[i]=a
        chunks=list(index_chunks(path,len(frames),variable))
        with path.open('rb') as stream, netCDF4.Dataset(path) as nc:
            for i,(offset,length) in enumerate(chunks):
                stream.seek(offset)
                decompressed=zlib.decompress(stream.read(length))
                if shuffle:
                    decompressed=np.frombuffer(decompressed,'u1').reshape(width,-1).T.tobytes()
                raw=np.frombuffer(decompressed,dtype=dtype).reshape(shape)
                if not np.array_equal(raw,np.load(frames[i])): raise ValueError(f"Chunk {i} differs from capture")
            for which,timestamp in enumerate(times):
                if timestamp not in viewer_times or not endpoints[0] <= timestamp <= endpoints[1]: continue
                i=round((timestamp-endpoints[0]).total_seconds()*20)
                prior=np.fromfile(site/f'd04-{viewer_times.index(timestamp)}.bin','<i2').reshape(*shape,3)[...,channel]
                decoded=np.asarray(nc[variable][i])
                expected=endpoint_codes(reference[which],field)*5
                if not np.array_equal(decoded,expected):
                    raise ValueError(f"Frame {i} differs from the same-run NetCDF history in {np.count_nonzero(decoded!=expected)} cells")
                diff=np.count_nonzero(decoded!=5*((prior.astype('i4')+2)//5))
                print(f'Frame {i} compared with viewer history at {times[which]}: {diff} differing cells',flush=True)
        index=dict(file=path.name,bytes=path.stat().st_size,width=width,scale=5,shape=shape,
                   historyChecks=[t.isoformat() for t in viewer_times if endpoints[0]<=t<=endpoints[1]],
                   field=field,signed=signed,shuffle=shuffle,start=endpoints[0].isoformat(),stepMs=50,chunks=chunks,heightsFt=HEIGHTS)
        (folder/'index.json').write_text(json.dumps(index,separators=(',',':'))+'\n')
        # Serialise publishers so independent captures can attach to the same site.
        import fcntl
        with (site/'.replay-publish.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            parent=json.loads((site/'manifest.json').read_text())
            parent['nativeLiftSinkReplay' if signed else 'nativeReplay']=f'{directory}/index.json'
            updated=Path(tmp)/'manifest.json'
            updated.write_text(json.dumps(parent,indent=2)+'\n')
            folder.rename(site/directory)
            updated.replace(site/'manifest.json')
        print(f'{len(frames)} verified frames, {index["bytes"]:,} bytes',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('scratch','run','site'): p.add_argument(name,type=Path)
    p.add_argument('--field',choices=('turbulence','lift-sink'),default='turbulence')
    p.add_argument('--start-second',type=int,help="Select a capture window by seconds since the root start")
    p.add_argument('--duration',type=int,default=60,help="Duration to verify and pack in seconds")
    a=p.parse_args()
    pack(a.scratch,a.run,a.site,a.field,a.start_second,a.duration)
