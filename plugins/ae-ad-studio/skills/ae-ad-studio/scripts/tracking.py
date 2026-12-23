"""Track a visible object in the reference, compress its trajectory into linear AE keys."""
from analysis import *
def simplify(points,tol=1.,pins=()):
    require(len(points)>0 and tol>=0,'空轨迹或无效容差')
    a=np.array(points,dtype=float)
    require(a.ndim==2 and a.shape[1]>=2 and np.isfinite(a).all()and np.all(np.diff(a[:,0])>0),'轨迹帧号或数值无效')
    keep=sorted({0,len(points)-1,*[i for i,r in enumerate(points)if r[0]in pins]})
    todo=list(zip(keep,keep[1:]))
    result=set(keep)
    while todo:
        i,k=todo.pop()
        if k-i<=1:continue
        u=(a[i+1:k,0]-a[i,0])/(a[k,0]-a[i,0])
        err=np.linalg.norm(a[i+1:k,1:]-a[i,1:]-u[:,None]*(a[k,1:]-a[i,1:]),axis=1)
        j=int(err.argmax())
        if err[j]>tol:
            m=j+i+1;result.add(m);todo.extend([(i,m),(m,k)])
    return [points[i]for i in sorted(result)]
def sample(v,t,hold=False):
    if not isinstance(v,list)or not v or not isinstance(v[0],list):return v
    if len(v)==1 or t<=v[0][0]:row=v[0][1:]
    elif t>=v[-1][0]:row=v[-1][1:]
    else:
        l,r=0,len(v)-1
        while l+1<r:
            mid=(l+r)//2
            if v[mid][0]<=t:l=mid
            else:r=mid
        a,b=v[l],v[r]
        f=0.0 if hold else (t-a[0])/(b[0]-a[0])
        row=[x+(y-x)*f for x,y in zip(a[1:],b[1:])]
    return row[0]if len(row)==1 else row


def camera_keys(j,rows,start,end,tol=1.5,pins=()):
    """Compose incremental global affine estimates in shot-local time. Flag ambiguous steps."""
    require(0<=start<end<=j['frames'] and end<=len(rows),'镜头区间越界')
    require(.01<=tol<=100,'镜头压缩容差异常')
    require(all(start<=f<end for f in pins),'固定帧不在镜头内')
    cx,cy=j['width']/2,j['height']/2
    dx=dy=angle=0.;size=1.
    ps=[];ss=[];rs=[];uncertain=[]
    for i in range(start,end):
        f,gap,_,_,estimate=rows[i]
        require(f==i,'运动数据与帧号不一致')
        if i>start:
            if estimate is None:
                if gap>1:uncertain.append(i)
            else:
                x,y,z,ang,vote=estimate
                if not(.87<=z<=1.15 and abs(ang)<=11 and vote>=.42 and abs(x)<j['width']*.16 and abs(y)<j['height']*.16):
                    uncertain.append(f)
                else:
                    theta=math.radians(ang)
                    u,w=z*math.cos(theta),z*math.sin(theta)
                    dx,dy=u*dx-w*dy+x,w*dx+u*dy+y
                    size*=z;angle+=ang
                    require(.1<size<10,'累计缩放异常，需拆为更短的镜头')
        ps.append([f,round(cx+dx,4),round(cy+dy,4)])
        ss.append([f,round(100*size,5)])
        rs.append([f,round(angle,5)])
    radius=max(1,math.hypot(cx,cy))
    return {'p':simplify(ps,tol,pins),'a':[cx,cy],
            's':simplify(ss,100*tol/radius,pins),'r':simplify(rs,math.degrees(tol/radius),pins),
            'curve':'linear'},uncertain

def read_range(root,j,start,end):
    cap=cv.VideoCapture(str(reference(root,j)))
    try:
        require(cap.isOpened(),'无法解码跟踪片段')
        if start:require(cap.set(cv.CAP_PROP_POS_FRAMES,start),'参考片不能定位到指定帧')
        for f in range(start,end):
            ok,img=cap.read()
            require(ok and img.shape[:2]==(j['height'],j['width']),'跟踪过程中解码中断或画幅变化')
            yield f,img
    finally:cap.release()

def camera_track(where,label,start,end,tol=1.5,pins=(),anchor=None,search=20):
    root,j=project(where,True)
    require(0<=start<end<=j['frames'] and all(start<=f<end for f in pins) and .01<=tol<=100,'镜头范围或关键帧超限')
    detail={}
    if anchor is None:
        rows=read(contained(root,'analysis/motion.json'))['rows']
        c,bad=camera_keys(j,rows,start,end,tol,pins)
        detail['mode']='global'
    else:
        from probes import anchor_measure,rect
        require(rect(anchor,j,8) and type(search)is int and 1<=search<=512 and end-start>=2,'背景取样或位移范围无效')
        x,y,w,h=anchor
        cx,cy=j['width']/2,j['height']/2
        ps=[];bad=[];trace=[];dx=dy=0
        for f,img in read_range(root,j,start,end):
            mono=cv.cvtColor(img,cv.COLOR_BGR2GRAY)
            if f==start:base=mono[y:y+h,x:x+w].copy()
            point=anchor_measure(mono,base,anchor,search)
            trace.append([f,point])
            if point is None:bad.append(f)
            else:dx,dy=point[:2]
            ps.append([f,cx+dx,cy+dy])
        require(start not in bad,'背景基准帧纹理太少、重复或没有搜索余量，需重选区域')
        c={'p':simplify(ps,tol,set(pins)|set(bad)),'a':[cx,cy],
           's':[[start,100],[end-1,100]],'r':[[start,0],[end-1,0]],'curve':'linear'}
        detail=dict(mode='anchor_translation',anchor=anchor,search=search,measurements=trace)
    out=contained(root,'analysis/camera-'+name(label)+'.json')
    dump(out,{'reference_sha256':j['reference_sha256'],'start':start,'end':end,'camera':c,'require_review':bad,
              **detail,'note':'以镜头首帧为基准。锚区模式仅量平移。无效帧暂用前值，必须复核，避免二次叠加镜头。'},new=True)
    return {'draft':str(out),'mode':detail['mode'],'frames':end-start,'keys':{k:len(c[k])for k in ('p','s','r')},'unverified_frames':len(bad),'codex_review':follow_tracking(bad)}

def follow_tracking(bad):
    from probes import runs
    return dict(reviewer='Codex',required=bool(bad),known_frames=len(set(bad)),intervals=runs(sorted(set(bad))),
                action='frames_then_recheck'if bad else 'normal_playback',request_user_review=False)

def validate_guard(guard):
    if guard is None:return
    from probes import validate_bands,bounded
    require(isinstance(guard,dict)and guard and set(guard)<={'target','min_target','occluder','max_occluder'},'身份限制字段无效')
    for field,ratio in [('target','min_target'),('occluder','max_occluder')]:
        if field in guard or ratio in guard:
            validate_bands(guard[field])
            require(bounded(guard[ratio],0,1),'覆盖比例必须在 0 到 1 之间')

def guard_at(img,guard):
    if not guard:return None
    from probes import mask
    if 'occluder'in guard and float(mask(img,guard['occluder']).mean())>guard['max_occluder']:return 'occluder'
    if 'target'in guard and float(mask(img,guard['target']).mean())<guard['min_target']:return 'target_lost'
    return None

def track(where,label,start,end,box,tol=1.5,pins=(),search=.8,correct=(),occluded=(),guard=None,seed_frame=None):
    root,j=project(where,True);name(label)
    require(0<=start<end<=j['frames'],'区间须为有效帧号，结束帧不包含在内')
    from probes import rect
    require(rect(box,j,8),'跟踪框越界或过小')
    x,y,w,h=box
    require(.1<=search<=5 and .01<=tol<=100 and all(start<=v<end for v in pins),'无效搜索范围、固定帧或容差')
    validate_guard(guard)
    hidden=set()
    for a,b in occluded:
        require(start<=a<b<=end,'遮挡段超出帧区间')
        hidden.update(range(a,b))
    fixes={}
    for frame,cx,cy in correct:
        f=int(frame)
        require(frame==f and start<=f<end and f not in hidden and f not in fixes,'纠偏帧越界、重复或位于遮挡段内')
        require(w/2<=cx<=j['width']-w/2 and h/2<=cy<=j['height']-h/2,'纠偏框越界')
        fixes[f]=(float(cx),float(cy))
    seed=start if seed_frame is None else seed_frame
    require(type(seed)is int and 0<=seed<j['frames'] and seed not in hidden,'身份参考帧越界或被遮挡')
    pos=[];bad=[];reasons=[];scores=[];base=None;prev=None
    if seed!=start:
        template=list(read_range(root,j,seed,seed+1))[0][1][y:y+h,x:x+w]
        require(not guard_at(template,guard),'身份参考帧已被遮挡或缺少目标特征')
        base=cv.cvtColor(template,cv.COLOR_BGR2GRAY);prev=base.copy()
        require(base.std()>4,'身份参考帧缺乏纹理')
    for f,img in read_range(root,j,start,end):
        mono=cv.cvtColor(img,cv.COLOR_BGR2GRAY)
        reason=None;confidence=1.
        if f in fixes:
            cx,cy=fixes[f]
            x,y=round(cx-w/2),round(cy-h/2)
            require(not guard_at(img[y:y+h,x:x+w],guard),'纠偏点被遮挡或缺少目标特征 '+str(f))
            base=mono[y:y+h,x:x+w].copy();prev=base.copy()
            require(base.std()>4,'纠偏区域缺乏纹理')
        elif f in hidden:
            confidence=None;reason='declared_occlusion'
        elif base is None:
            require(not guard_at(img[y:y+h,x:x+w],guard),'初始区域被遮挡，请用 --seed-frame 指定同一位置的清晰帧')
            base=mono[y:y+h,x:x+w].copy();prev=base.copy()
            require(base.std()>4,'所选区域缺乏纹理，改用更明显的轮廓')
        else:
            dx,dy=max(1,int(w*search)),max(1,int(h*search))
            l=max(0,x-dx);t=max(0,y-dy);r=min(mono.shape[1],x+w+dx);b=min(mono.shape[0],y+h+dy)
            roi=mono[t:b,l:r]
            current=cv.matchTemplate(roi,prev,cv.TM_CCOEFF_NORMED)
            initial=cv.matchTemplate(roi,base,cv.TM_CCOEFF_NORMED)
            mix=.62*current+.38*initial
            _,confidence,_,(xx,yy)=cv.minMaxLoc(mix)
            xx0,yy0=l+xx,t+yy
            reason=guard_at(img[yy0:yy0+h,xx0:xx0+w],guard)
            if not reason and (confidence<.54 or float(initial[yy,xx])<.30):reason='low_confidence'
            if not reason and (abs(xx0-x)>=dx or abs(yy0-y)>=dy):reason='search_boundary'
            # A second plausible match outside the peak means identity is ambiguous.
            sx,sy=max(3,w//4),max(3,h//4)
            mix[max(yy-sy,0):yy+sy+1,max(xx-sx,0):xx+sx+1]=-1
            if not reason and confidence-float(mix.max())<.035:reason='ambiguous'
            if not reason:
                x,y=xx0,yy0
                if confidence>=.62:prev=mono[y:y+h,x:x+w].copy()
        if reason:bad.append(f);reasons.append([f,reason])
        scores.append(round(float(confidence),4) if confidence is not None else None)
        u,v=fixes.get(f,(x+w/2,y+h/2))
        if reason and pos:u,v=pos[-1][1:]
        pos.append([f,u,v])
    protected=set(pins)|set(fixes)
    for f in bad:
        if f-1 not in hidden:protected.update([f-1,f])
        if f+1 not in hidden:protected.update([f,f+1])
    keys=simplify(pos,tol,protected)
    largest=max(float(np.linalg.norm(np.asarray(sample(keys,n))-a))for n,*a in pos)
    res={'reference_sha256':j['reference_sha256'],'start':start,'end':end,'initial_box':box,'keys':keys,'require_review':bad,'scores':scores,
         'reasons':reasons,'seed_frame':seed,'corrections':list(correct),'guard':guard,'occluded':list(occluded),
         'max_compression_error_px':largest,'note':'纠偏坐标为跟踪框中心。被遮挡或匹配不可靠时只占位，不更新模板。压缩误差不代表真实定位误差。'}
    fout=contained(root,'analysis/track-'+label+'.json');dump(fout,res,new=True)
    return {'track':str(fout),'samples':len(pos),'keys':len(keys),'unverified_frames':len(bad),'codex_review':follow_tracking(bad),'max_key_error_px':round(largest,3)}

