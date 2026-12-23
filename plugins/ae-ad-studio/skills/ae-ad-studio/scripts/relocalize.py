"""Independent measurements for uncertain gestures, moving objects and rail endpoints.
Coordinates are always from actual frames. A missing value never becomes zero.
"""
import cv2 as cv
import numpy as np
from core import require
from timeline import vec

def shape_fields(p,j):
    from probes import bounded
    mode=p['mode']
    if mode=='edge':
        w=p['half_width'];m=p['min_support'];length=p['min_run']
        require(p['side'] in ('left','right','top','bottom') and bounded(p.get('slope',0),-1,1),
                '杆端需要方向与合法的斜率')
        require(type(w)is int and 1<=w<=128 and type(m)is int and 1<=m<=2*w+1 and
                type(length)is int and 2<=length<=p['search'],'杆端取样带、支撑像素或最短连续长度无效')
        return {'side','slope','half_width','min_support','min_run'}
    if mode=='moving_disk':
        r=p['radius'];clean=p['clean']
        require(type(r)is int and 3<=r<=min(512,min(j['width'],j['height'])/2) and
                type(p['change'])is int and 1<=p['change']<=255,'运动圆形半径或底图差值无效')
        require(isinstance(clean,list) and 1<=len(clean)<=4 and all(type(n)is int and
                0<=n<j['frames'] for n in clean) and len(set(clean))==len(clean)
                and not set(clean).intersection(a[0]for a in p['samples']),'干净背景帧应与被测帧分开')
        require(bounded(p.get('minimum',.58),.35,1) and bounded(p.get('unique',.012),.001,1),'运动轮廓置信条件无效')
        return {'radius','clean','change','minimum','unique'}
    return set()

def check_second(p):
    from probes import validate_bands,bounded
    sc=p['rescan']
    require(isinstance(sc,dict) and set(sc)-{'bridge','margin','min_fill','crosscheck','preserve'}=={'bands','window','size','min_area','search','point'},
            '补测应显式声明第二种分割条件、区域、尺寸、面积、搜索距离和位置基准')
    validate_bands(sc['bands'])
    require(type(sc.get('preserve',False))is bool and type(sc.get('crosscheck',False))is bool and bounded(sc.get('min_fill',0),0,1),'二次定位的交叉检查或实心率配置无效')
    require(type(sc.get('bridge',False))is bool and ('margin'not in sc or
            type(sc['margin'])is int and 3<=sc['margin']<=sc['search']),'补测高光连接或候选间距无效')
    box=sc['window'];size=sc['size']
    require(vec(box,4) and all(type(x)is int for x in box) and 2<=min(box[2:]) and max(box[2:])<=2048 and
            vec(size,2) and 1<=size[0]<=size[1]<=min(box[2:]) and type(sc['min_area'])is int
            and 0<sc['min_area']<=min(size[1]**2,box[2]*box[3]) and type(sc['search'])is int
            and 1<=sc['search']<=512 and sc['point']in ('center','top_left'),'补测分割参数无效')

def silhouette(im,p,px,py):
    """Use a fresh two-sided mask. Never accept partial components at the frame or ROI boundary."""
    from probes import mask
    q=p['rescan'];x,y,w,h=q['window'];x+=round(px);y+=round(py)
    x2=min(x+w,im.shape[1]);y2=min(y+h,im.shape[0]);x=max(0,x);y=max(0,y)
    if x2<=x or y2<=y:return None
    roi=mask(im[y:y2,x:x2],q['bands'])
    if q.get('bridge'):
        # Close isolated 1–2 px highlights. Preserve clipped borders so they cannot become a false interior point.
        kernel=cv.getStructuringElement(cv.MORPH_ELLIPSE,(3,3))
        roi=cv.morphologyEx(roi,cv.MORPH_CLOSE,kernel,borderType=cv.BORDER_REPLICATE)
    _,_,stats,centers=cv.connectedComponentsWithStats(roi)
    points=[]
    for n,(a,b,u,v,count)in enumerate(stats[1:],1):
        if (a<=0 or b<=0 or a+u>=roi.shape[1] or b+v>=roi.shape[0] or count<q['min_area']
            or min(u,v)<q['size'][0] or max(u,v)>q['size'][1]):continue
        xx,yy=centers[n]if q['point']=='center'else (a,b)
        dist=float(np.hypot(xx+x-px,yy+y-py))
        if dist<q['search']:points.append((dist,[round(float(xx+x),3),round(float(yy+y),3),int(count)]))
    points.sort()
    if not points or (len(points)>1 and points[1][0]-points[0][0]<q.get('margin',float('inf'))):return None
    return points[0][1]

def edge(im,p,px,py):
    """Measure the last supported pixel in the declared direction along a fixed straight guide."""
    from probes import mask
    vertical=p['side']in ('top','bottom')
    if vertical:im=im.transpose(1,0,2);px,py=py,px
    n=p['search'];w=p['half_width'];slope=p.get('slope',0)
    cols=np.arange(max(0,round(px)-n),min(round(px)+n+1,im.shape[1]))
    if len(cols)<p['min_run']:return None
    centers=py+slope*(cols-px)
    rows=np.rint(centers).astype(int)[:,None]+np.arange(-w,w+1)
    valid=(rows>=0)&(rows<im.shape[0])
    band=im[rows.clip(0,im.shape[0]-1),cols[:,None]]
    counts=(mask(band,p['bands'])*valid).sum(axis=1)
    flags=(counts>=p['min_support']).astype('int8')
    endpoints=np.flatnonzero(np.diff(np.r_[0,flags,0])).reshape(-1,2)
    pieces=[(lo,hi)for lo,hi in endpoints if hi-lo>=p['min_run']]
    if not pieces:return None
    i=pieces[0][0]if p['side']in ('top','left')else pieces[-1][1]-1
    if i==0 or i==len(cols)-1 or not valid[i].all():return None
    point=[int(cols[i]),round(float(centers[i]),3)]
    if vertical:point.reverse()
    return [*point,int(counts[i])]

def disk(im,p,px,py,clean):
    from probes import mask
    x,y=round(px),round(py);r=p['radius'];n=p['search']
    lowx=max(0,x-r-n);lowy=max(0,y-r-n)
    roi=np.s_[lowy:y+r+n+1,lowx:x+r+n+1]
    seg=mask(im[roi],p['bands'])
    if min(seg.shape)<=2*r+1:return None
    for blank in clean:
        diff=cv.absdiff(im[roi],blank[roi])
        seg&=(diff.sum(axis=2)>3*p['change']).astype('uint8')
    yy,xx=np.ogrid[-r:r+1,-r:r+1]
    tpl=((xx**2+yy**2)<=r*r).astype('uint8')
    score=cv.matchTemplate(seg,tpl,cv.TM_CCOEFF_NORMED)
    _,best,_,(u,v)=cv.minMaxLoc(score)
    if (best<p.get('minimum',.58) or u<=0 or v<=0 or u>=score.shape[1]-1 or v>=score.shape[0]-1):
        return None
    guard=max(2,round(r/8))
    score[max(0,v-guard):v+guard+1,max(0,u-guard):u+guard+1]=-2
    if best-float(score.max())<p.get('unique',.012):return None
    return [int(lowx+u+r),int(lowy+v+r),round(float(best),5)]

