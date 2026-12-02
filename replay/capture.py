"""Capture the second simulated minute on the pinned, resident 10 m Ed Levin grid."""
import os
from pathlib import Path

import cupy as cp
from cupyx.scipy.ndimage import uniform_filter
import numpy as np

HEIGHTS_FT = (50, 75, 100, 150, 200, 300, 500, 750, 1000, 1500, 2000, 3000, 4500, 6000)
_output = os.environ.get("RASP_REPLAY_SCRATCH")
_field = os.environ.get("RASP_REPLAY_FIELD", "turbulence")
_start_second = int(os.environ.get("RASP_REPLAY_START_SECOND", "60"))
_duration = int(os.environ.get("RASP_REPLAY_DURATION_SECONDS", "60"))
_weight = None
_heights = None

# Model geopotential and W share staggered vertical interfaces. Use double precision
# in the diagnostic to match export_viewer.volume, including its rounding to ft/min.
_sample = cp.ElementwiseKernel(
    'raw float32 w, raw float32 ph, raw float32 base, raw float32 terrain, '
    'raw float64 heights, int32 planesize, int32 nz, int32 flatbase',
    'float64 out',
    """
    int cell = i % planesize;
    double target = (heights[i / planesize] + terrain[cell]) * 9.81;
    int lo = 0, hi = nz-1;
    while (hi-lo > 1) {
        int k=(lo+hi)/2, j=k*planesize+cell;
        if (double(ph[j])+base[flatbase?k:j] < target) lo=k; else hi=k;
    }
    int a=lo*planesize+cell, b=hi*planesize+cell;
    double lower=double(ph[a])+base[flatbase?lo:a];
    double upper=double(ph[b])+base[flatbase?hi:b];
    double f=(target-lower)/(upper-lower);
    out=(f < -1.e-6 || f > 1.000001 || upper<=lower) ? __longlong_as_double(0x7ff8000000000000LL) :
        double(w[a])*(1.-f)+double(w[b])*f;
    """, 'ed_levin_height_w')


def record(node, clock):
    global _weight, _heights
    if not _output:
        return
    ticks = clock.ticks + clock.step_ticks
    if not _start_second*clock.tick_den <= ticks <= (_start_second+_duration)*clock.tick_den:
        return
    if 20*clock.step_ticks != clock.tick_den or (20*ticks) % clock.tick_den:
        raise ValueError("Expected the 0.05 s d04 clock")
    step = 20*ticks//clock.tick_den
    state = node.state
    nz, ny, nx = state.w.shape
    if _heights is None:
        _heights = cp.asarray(HEIGHTS_FT, dtype=cp.float64)*.3048
    w = _sample(state.w, state.php, state.phb, state.ht, _heights, nx*ny, nz,
                int(state.phb.ndim==1), size=len(HEIGHTS_FT)*ny*nx).reshape(-1,ny,nx)
    if _field == "lift-sink":
        velocity = w
        byte, short = cp.int8, cp.int16
    elif _field == "turbulence":
        if _weight is None:
            _weight = uniform_filter(cp.ones((ny,nx), cp.float64), size=5, mode="constant")
        def mean(a):
            return uniform_filter(a, size=(1,5,5), mode="constant") / _weight
        velocity = cp.sqrt(cp.maximum(0., mean(w*w)-mean(w)**2))
        byte, short = cp.uint8, cp.uint16
    else:
        raise ValueError(f"Unknown replay field {_field}")
    codes = cp.floor((cp.rint(velocity*(60/.3048))+2)/5)
    low, high = float(codes.min()), float(codes.max())
    if not (np.iinfo(short).min <= low <= high <= np.iinfo(short).max):
        raise ValueError(f"Invalid {_field} range {low} .. {high}")
    fits_byte = np.iinfo(byte).min <= low and high <= np.iinfo(byte).max
    packed = codes.astype(byte if fits_byte else short).get()
    destination = Path(_output)/f"{step:04d}.npy"
    with destination.open("xb") as f:
        np.save(f,packed,allow_pickle=False)
