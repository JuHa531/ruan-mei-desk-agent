"""只把整段声音升降零点几个半音(TD-PSOLA)，音色和长度不变。由 mood_pitch_client.py 按需启动。
每行一个 JSON：{"wav": base64, "shift": 半音} -> {"wav": base64} 或 {"error": 原因}。
"""
import os,sys
for k in('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','NUMBA_NUM_THREADS'):os.environ[k]='1'
import base64,io,json
OUT=os.fdopen(os.dup(1),'w',encoding='ascii');os.dup2(2,1)   # 依赖库的打印不能混进结果
import numpy as np,librosa,soundfile as sf
from scipy.signal import butter,sosfiltfilt
from scipy.ndimage import median_filter,gaussian_filter1d
H=.005
def f0(x,sr):
    y=librosa.resample(x,orig_sr=sr,target_sr=16000);f,v,_=librosa.pyin(y,fmin=90,fmax=480,sr=16000,frame_length=1024,hop_length=80)
    return np.where(v,f,np.nan)
def voiced(f):
    med=np.nanmedian(f);st=12*np.log2(f/med);ok=~np.isnan(st)&(st>-8)&(st<12);runs=[];a=None
    for i,o in enumerate(list(ok)+[False]):
        if o and a is not None and abs(st[i]-st[i-1])>3:runs.append((a,i));a=i
        if o and a is None:a=i
        if not o and a is not None:runs.append((a,i));a=None
    return st,[r for r in runs if r[1]-r[0]>=10]
def marks(x,sr,f,runs):
    lp=sosfiltfilt(butter(4,900,fs=sr,output='sos'),x);lp=lp*(1 if (lp**3).mean()>0 else -1);M=[];V=[]
    per=lambda n:sr/np.interp(n/sr/H,np.arange(len(f)),ff)
    ok=~np.isnan(f);ff=np.interp(np.arange(len(f)),np.where(ok)[0],f[ok]);step=int(.005*sr);pos=0
    for a,b in runs:
        s,e=int(a*H*sr),min(int(b*H*sr),len(x)-1)
        p=int(per(s));c=s+int(np.argmax(lp[s:s+p]))
        while pos<c-step//2:M.append(pos);V.append(0);pos+=step
        while c<e:
            M.append(c);V.append(1);p=per(c);n=int(c+p);r=int(.18*p);lo=max(0,n-r)
            if n+r>=len(x):break
            w=1-.4*abs(np.arange(lo,n+r)-n)/r;q=int(p*.5);t=lp[max(0,c-q):c+q]
            seg=lp[lo-q:n+r+q]
            cc=np.correlate(seg,t,'valid')[:n+r-lo] if len(t)==2*q and lo>=q and len(seg)==n+r-lo+2*q else lp[lo:n+r]
            c=lo+int(np.argmax(cc*w[:len(cc)] if cc.max()>0 else cc))
        pos=M[-1]+step
    while pos<len(x):M.append(pos);V.append(0);pos+=step
    return np.array(M),np.array(V)
def shape(x,sr,f,k,sh,clip=3.5):
    st,runs=voiced(f);T=np.zeros(len(f));known=np.zeros(len(f),bool)
    for a,b in runs:
        z=gaussian_filter1d(median_filter(st[a:b],5,mode='nearest'),3,mode='nearest');T[a:b]=np.clip((k-1)*z,-clip*.7,clip)+sh;known[a:b]=1
    i=np.arange(len(f));T=gaussian_filter1d(np.interp(i,i[known],T[known]),4)
    M,V=marks(x,sr,f,runs);M=np.concatenate([[0],M[M>0],[len(x)-1]]);V=np.concatenate([[0],V[-(len(M)-2):],[0]])
    r=2**(np.interp(M/sr/H,i,T)/12);y=np.zeros(len(x)+4000);w=np.zeros(len(x)+4000);t=float(M[0]);j=0;N=len(M)
    while t<len(x):
        j=int(np.argmin(abs(M-t)));L=M[j]-M[max(j-1,0)];R=M[min(j+1,N-1)]-M[j]
        L=min(L,1200);R=min(R,1200);wl=np.sin(np.pi/2*np.arange(L)/max(L,1))**2;wr=np.cos(np.pi/2*np.arange(R)/max(R,1))**2;g=np.concatenate([wl,wr])
        s=int(round(t))-L;seg=x[M[j]-L:M[j]+R];o=max(0,-s);y[s+o:s+len(g)]+=(seg*g)[o:];w[s+o:s+len(g)]+=g[o:]
        gap=R if R>0 else L
        if V[j] and V[min(j+1,N-1)]:t+=gap/r[j]
        else:t=float(M[j+1]) if j+1<N and M[j+1]>t+1 else t+max(gap,1)
        if j>=N-1:break
    y=y[:len(x)]/np.maximum(w[:len(x)],.35);return y,T
def process(data,shift):
    x,sr=sf.read(io.BytesIO(data))
    if x.ndim!=1:raise ValueError('只支持单声道')
    y=shape(x,sr,f0(x,sr),1,shift)[0]
    if len(y)!=len(x) or not np.isfinite(y).all():raise ValueError('处理结果异常')
    y=y*min(1,.97/max(abs(y).max(),1e-9));b=io.BytesIO();sf.write(b,y,sr,format='WAV',subtype='PCM_16');return b.getvalue()
if __name__=='__main__':
    for line in sys.stdin:
        try:
            q=json.loads(line);r={'wav':base64.b64encode(process(base64.b64decode(q['wav']),float(q['shift']))).decode('ascii')}
        except Exception as e:r={'error':'%s: %s'%(type(e).__name__,e)}
        OUT.write(json.dumps(r)+'\n');OUT.flush()
