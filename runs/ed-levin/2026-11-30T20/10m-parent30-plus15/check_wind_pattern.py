"""Measure displacement of the varying W pattern on equal-AGL planes."""
from pathlib import Path
import argparse
import numpy as np
from scipy.signal import correlate
p=argparse.ArgumentParser();p.add_argument('--seconds',type=int,default=900);args=p.parse_args()
root=Path('/work/runs/ed-levin/2026-11-30T20/10m-parent30-plus15')
files=root/'continuous-frames'
levels=[0,5,8]
# 5 s sampling, 10 s correlation lag. The template excludes the outer 400 m.
steps=np.arange(1920,1920+args.seconds+1,5)*20
raw=np.stack([np.load(files/f'{s}.npy')[levels,20:-20,20:-20] for s in steps]).astype('f4')
data=raw-raw.mean(axis=0)
def displacement(a,b):
    margin=20; radius=12
    template=a[margin:-margin,margin:-margin].copy()
    template-=template.mean()
    area=b[margin-radius:-(margin-radius),margin-radius:-(margin-radius)]
    # Pearson correlation across spatial translations. Each candidate reads
    # the same number of cells. Positive x/y mean grid east/north.
    def window_sums(v):
        c=np.pad(v.astype('f8'),((1,0),(1,0))).cumsum(0).cumsum(1);h,w=template.shape
        return c[h:,w:]-c[:-h,w:]-c[h:,:-w]+c[:-h,:-w]
    num=correlate(area,template,mode='valid',method='fft')
    var=np.maximum(window_sums(area*area)-window_sums(area)**2/template.size,0)
    den=np.sqrt(var*np.sum(template*template,dtype='f8'))
    rms=np.divide(num,den,out=np.zeros_like(num),where=den>0)
    y,x=np.unravel_index(np.argmax(rms),rms.shape)
    return (x-radius,y-radius,rms[y,x],rms[radius,radius])
toy=np.random.default_rng(0).normal(size=(260,260)).astype('f4')
assert displacement(toy,np.roll(toy,(4,-3),(0,1)))[:2]==(-3,4)
for k,h in enumerate((50,300,1000)):
    # Use nonoverlapping 10 s pairs to avoid counting window overlaps twice.
    m=np.array([displacement(data[i,k],data[i+2,k]) for i in range(0,len(data)-2,2)])
    vals=m[:,:2] # cells in 10 s == metres/second on this grid
    print(h,'ft:',len(m),'pairs; median grid u/v [m/s]',np.median(vals,axis=0),'p10-p90',np.percentile(vals,[10,90],axis=0).tolist(),'median corr [best,zero]',np.round(np.median(m[:,2:],axis=0),3),'search-edge',int(np.any(np.abs(vals)==12,axis=1).sum()))
