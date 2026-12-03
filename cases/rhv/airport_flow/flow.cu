// D3Q19 pull streaming, half-link no-slip bounce back, and regularized LES collision.
// Store f_i - w_i in FP32: the small wind perturbation stays well represented.
#ifdef TALL_TERRAIN
typedef unsigned short Height;
#else
typedef unsigned char Height;
#endif
__constant__ int vx[19]={0,1,-1,0,0,0,0,1,-1,1,-1,1,-1,1,-1,0,0,0,0};
__constant__ int vy[19]={0,0,0,1,-1,0,0,1,-1,-1,1,0,0,0,0,1,-1,1,-1};
__constant__ int vz[19]={0,0,0,0,0,1,-1,0,0,0,0,1,-1,-1,1,1,-1,-1,1};
__device__ inline float weight(int q){return q==0?1.f/3:q<=6?1.f/18:1.f/36;}
__device__ inline int opposite(int q){return q==0?0:(q%2?q+1:q-1);}
__device__ inline float eq(int q,float rho,float u,float v,float w){
    float cu=vx[q]*u+vy[q]*v+vz[q]*w;
    return weight(q)*((rho-1.f)+rho*(3.f*cu+4.5f*cu*cu-1.5f*(u*u+v*v+w*w)));
}
__device__ inline float4 parent(const float4* a,const float4* b,int x,int y,int z,int ox,int oy,float t){
    float gx=(x+ox+.5f)/10.f-.5f,gy=(y+oy+.5f)/10.f-.5f;
    int i=(int)gx,j=(int)gy; float fx=gx-i,fy=gy-j;
    float4 result=make_float4(0,0,0,0);
    #pragma unroll
    for(int k=0;k<4;k++){
        int ix=k%2,iy=k/2;int index=((z*300+j+iy)*300+i+ix);
        float c=(ix?fx:1-fx)*(iy?fy:1-fy);
        float4 s=a[index],e=b[index];
        result.x+=c*(s.x+t*(e.x-s.x));result.y+=c*(s.y+t*(e.y-s.y));result.z+=c*(s.z+t*(e.z-s.z));
    }
    return result;
}
extern "C" __global__ void initialize(float *f,const Height* solid,const float4* a,const float4* b,
    int nx,int ny,int nz,int ox,int oy,float dt){
    int idx=blockIdx.x*blockDim.x+threadIdx.x,n=nx*ny*nz;
    if(idx>=n)return;
    int xy=idx%(nx*ny),x=xy%nx,y=xy/nx,z=idx/(nx*ny);
    float4 u=make_float4(0,0,0,0);
    if(z>=solid[xy])u=parent(a,b,x,y,z,ox,oy,0);
    #pragma unroll
    for(int q=0;q<19;q++)f[(long long)q*n+idx]=eq(q,1.f,u.x*dt,u.y*dt,u.z*dt);
}
extern "C" __global__ void step(const float* __restrict__ f,float* __restrict__ out,const Height* solid,
    const float4* a,const float4* b,int nx,int ny,int nz,int ox,int oy,float dt,float t,float tau0){
    int idx=blockIdx.x*blockDim.x+threadIdx.x,n=nx*ny*nz;
    if(idx>=n)return;
    int xy=idx%(nx*ny),x=xy%nx,y=xy/nx,z=idx/(nx*ny);
    if(z<solid[xy])return;
    int edge=min(min(x,nx-1-x),min(min(y,ny-1-y),nz-1-z));
    float4 target=make_float4(0,0,0,0);
    if(edge<8)target=parent(a,b,x,y,z,ox,oy,t);
    if(edge==0){
        for(int q=0;q<19;q++)out[(long long)q*n+idx]=eq(q,1,target.x*dt,target.y*dt,target.z*dt);
        return;
    }
    float rho=1,u=0,v=0,w=0,xx=0,yy=0,zz=0,xyStress=0,xz=0,yz=0;
    #pragma unroll
    for(int q=0;q<19;q++){
        int sx=x-vx[q],sy=y-vy[q],sz=z-vz[q];
        int sxy=sy*nx+sx;
        bool wall=sz<solid[sxy];
        float val=wall?f[(long long)opposite(q)*n+idx]:f[(long long)q*n+sz*nx*ny+sxy];
        rho+=val;u+=vx[q]*val;v+=vy[q]*val;w+=vz[q]*val;
        xx+=vx[q]*vx[q]*val; yy+=vy[q]*vy[q]*val; zz+=vz[q]*vz[q]*val;
        xyStress+=vx[q]*vy[q]*val;xz+=vx[q]*vz[q]*val;yz+=vy[q]*vz[q]*val;
    }
    u/=rho;v/=rho;w/=rho;
    float dr=(rho-1.f)/3.f;
    xx-=rho*u*u+dr;yy-=rho*v*v+dr;zz-=rho*w*w+dr;
    xyStress-=rho*u*v;xz-=rho*u*w;yz-=rho*v*w;
    float norm=sqrtf(2.f*(xx*xx+yy*yy+zz*zz+2.f*(xyStress*xyStress+xz*xz+yz*yz)));
    float tau=.5f*(tau0+sqrtf(tau0*tau0+18.f*.16f*.16f*norm/rho));
    float keep=1.f-1.f/tau;
    // Match ArWen gently over the outer eight cells; the interior has no nudging.
    float blend=edge<8?.12f*(1-edge/8.f)*(1-edge/8.f):0;
    #pragma unroll
    for(int q=0;q<19;q++){
        float h=(vx[q]*vx[q]-1.f/3)*xx+(vy[q]*vy[q]-1.f/3)*yy+(vz[q]*vz[q]-1.f/3)*zz
               +2.f*(vx[q]*vy[q]*xyStress+vx[q]*vz[q]*xz+vy[q]*vz[q]*yz);
        float post=eq(q,rho,u,v,w)+4.5f*weight(q)*keep*h;
        if(edge<8)post+=blend*(eq(q,1,target.x*dt,target.y*dt,target.z*dt)-post);
        out[(long long)q*n+idx]=post;
    }
}
extern "C" __global__ void sample(const float* f,const Height* bare,const Height* solid,float4* out,
    int nx,int ny,int nz,float dt,int height){
    int xy=blockIdx.x*blockDim.x+threadIdx.x,plane=nx*ny;
    if(xy>=plane)return;
    int z=bare[xy]+height;
    if(z>=nz || z<solid[xy]){out[xy]=make_float4(0,0,0,0);return;}
    float rho=1,u=0,v=0,w=0;
    for(int q=0;q<19;q++){
        float val=f[(long long)q*plane*nz+z*plane+xy];
        rho+=val;u+=vx[q]*val;v+=vy[q]*val;w+=vz[q]*val;
    }
    out[xy]=make_float4(u/(rho*dt),v/(rho*dt),w/(rho*dt),rho);
}
