"""Screen-space checks against genuine AE renders. Explicit ROIs avoid silent visual guesses."""
from rules import *
from ae_host import *
from analysis import frames
import cv2 as cv, numpy as np
def crop(a,box):
    x,y,w,h=map(int,box)
    require(w>2 and h>2 and 0<=x<=a.shape[1]-w and 0<=y<=a.shape[0]-h,'取样区越界 '+str(box))
    return a[y:y+h,x:x+w]

def region_diff(a,b,box):return float(cv.absdiff(crop(a,box),crop(b,box)).mean())
def world_point(doc,r,p,f):
    if r['comp']==doc['master']:return p
    master=loc(doc,doc['master'])
    cams=[l for l in master['layers']if l.get('src')==r['comp'] and active(l,f)]
    require(len(cams)==1 and cams[0]['start']==0 and not cams[0].get('remap'),'嵌套或变速镜头需标明屏幕取样位置')
    comp=loc(doc,r['comp']);cam=cams[0]
    center=cam.get('a',[comp['w']/2,comp['h']/2])
    return attachment(cam,f,[p[0]-center[0],p[1]-center[1]],master)
def expected_hit(doc,r,f):
    if r.get('visual',{}).get('points'):return sample(r['visual']['points'],f)
    t=find(loc(doc,r['comp']),r['target'])
    return world_point(doc,r,attachment(t,f,r['offset'] if 'offset'in r else [0,0],loc(doc,r['comp'])),f)
def visual_hit(a,b,p,tol,rad):
    x,y=p;h,w=a.shape[:2]
    cx,cy=round(x),round(y)
    q=max(8,int(min(rad,cx,cy,w-cx-1,h-cy-1)))
    box=(cx-q,cy-q,q*2,q*2)
    delta=cv.absdiff(crop(a,box),crop(b,box)).max(axis=2)
    pts=cv.findNonZero((delta>max(24,float(delta.max())*.37)).astype('uint8'))
    require(pts is not None and len(pts)>8,'没有观察到跟随受击的有效像素')
    coords=pts.reshape(-1,2).astype(float)
    lo,hi=np.percentile(coords,[2,98],axis=0)
    center=(lo+hi)/2+[box[0]+.5,box[1]+.5]
    require(delta[q-3:q+3,q-3:q+3].max()>18 or np.min(np.linalg.norm(coords-[q,q],axis=1))<q*.42,'目标区域内没有足够的亮核或环形响应')
    return round(float(close_enough(p,center,tol,'渲染受击光核')),3)

def icon(a,img,box,minimum=.83):
    piece=crop(a,box)
    h,w=piece.shape[:2]
    # Area downsampling here is a numerical comparison only.
    b=cv.resize(img,(w,h),interpolation=cv.INTER_AREA)
    y,x=np.ogrid[:h,:w]
    m=((x+.5-w/2)/(w/2))**2+((y+.5-h/2)/(h/2))**2<.74**2
    q1=piece[m].astype(float).ravel();q2=b[m].astype(float).ravel()
    require(q1.std()>5 and q2.std()>5,'图标纹理不足以自动判定')
    corr=float(np.corrcoef(q1,q2)[0,1])
    require(corr>=minimum,f'图标与标定素材不符，相关系数 {corr:.3f}')
    return round(corr,4)

def rotation_frame(img,ring):
    x,y,r=ring
    require(r>4 and min(x,y,img.shape[1]-1-x,img.shape[0]-1-y)>r,'轮组标定区域不完整')
    a=np.arange(360,dtype=np.float32)*np.pi/180
    radii=np.linspace(.55*r,r,12,dtype=np.float32)[:,None]
    return cv.remap(cv.cvtColor(img,cv.COLOR_BGR2GRAY),x+np.cos(a)*radii,y+np.sin(a)*radii,cv.INTER_LINEAR).astype(float)
def rotating(a,b,bound=22):
    require(a.std()>4 and b.std()>4,'轮组无可追踪纹理')
    def cost(t):return float(np.abs(b-np.roll(a,t,axis=1)).mean())
    return min(sorted(range(-bound,bound+1),key=abs),key=cost)
def belt_motion(a,b,region,limit=9,axis=0):
    x,y,w,h=region;u=crop(a,region)
    require(u.std()>3,'履带无纹理')
    def cost(t):
        dx,dy=(0,t)if axis else (t,0)
        return cv.absdiff(u,crop(b,[x+dx,y+dy,w,h])).mean()
    return min(sorted(range(-limit,limit+1),key=abs),key=cost)

def opaque_cores(seen,hidden,inside):
    """Freeze stroke samples from the ordinary A/B render, before matte rendering."""
    boxes=[]
    for box in inside:
        x,y,w,h=box
        delta=cv.absdiff(crop(seen,box),crop(hidden,box)).max(axis=2)
        floor=max(24,float(np.quantile(delta,.95))*.55)
        # Prefer pixels surrounded by a full 5x5 strong difference. For finer
        # strokes accept 3x3 support. Never sample a single pixel or block noise.
        picked=[]
        for size in (5,3):
            if min(w,h)<size:continue
            strength=cv.erode(delta,np.ones((size,size),np.uint8),
                              borderType=cv.BORDER_CONSTANT,borderValue=0)
            for _ in range(3):
                _,peak,_,(u,v)=cv.minMaxLoc(strength)
                if peak<floor:break
                picked.append([x+u-1,y+v-1,3,3])
                margin=max(4,min(w,h)//3)
                strength[max(0,v-margin):v+margin+1,max(0,u-margin):u+margin+1]=0
            if picked:break
        require(picked,'原画与关层对照中没有可靠字芯，不能自动判断透明度')
        boxes.extend(picked)
    require(boxes,'没有可核验的字芯')
    return boxes

def _matte_measure(images,start,j,v,ids,cores=None):
    outer=[];inner=[];measured=set()
    for i,image in enumerate(images,start):
        if i not in ids:continue
        w=j['width'];require(image.shape[:2]==(j['height'],w*2),'透明度实测画面尺寸不符')
        a=(image[:,w:].astype(np.float32)-image[:,:w].astype(np.float32)).mean(axis=2)
        alpha=np.clip(1-a/255.,0,1)
        probes=cores[i] if cores is not None else v.get('opaque',v['inside'])
        require(probes and v['outside'],'缺少透明度字芯或外侧取样区')
        outer.extend(float(np.quantile(crop(alpha,box),.99))for box in v['outside'])
        inner.extend(float(np.median(crop(alpha,box)))for box in probes)
        measured.add(i)
    require(measured==set(ids),'黑白底实渲缺少取样帧')
    require(outer and inner and max(outer)<=v.get('alpha_out',.04)and min(inner)>=v.get('alpha_in',.92),'名牌外侧残留背景或内部意外透底')
    result=dict(outside_max_p99=round(max(outer),4),inside_min_median=round(min(inner),4),frames=len(measured),method='black-white-mattes')
    if cores is not None:
        result.update(core_source='pre-matte-layer-difference',opaque_by_frame={str(i):cores[i] for i in ids})
    return result

def matte_proof(root,j,doc,src,temp,r,ids,cores=None):
    """Estimate opacity from the difference between the same badge on black and white."""
    v=r['visual']
    require(r['comp']==doc['master']and j['width']<=15000 and len(ids)>0,'双底透明度检测需使用主合成上的名牌图层')
    isolated=hide_specs(doc,r)
    require(isolated and all(k==doc['master']for k,_ in isolated),'名牌图层不在主合成')
    info={'file':src.as_posix(),'master':doc['master'],'keep':[idx for _,idx in isolated]}
    temp.mkdir()
    script=temp/'alpha.jsx';proof=temp/'alpha.aep'
    body=(HOME/'templates/alpha.jsx').read_text('utf-8-sig').replace('/*INPUT*/',json.dumps(info,ensure_ascii=True))
    script.write_text(body,encoding='utf-8-sig')
    require(invoke([host()/'AfterFX.com','-m','-r',script],root)==0 and proof.is_file()and b'AE_ALPHA_READY'in proof.read_bytes(),'透明底核验工程未通过')
    start,end=min(ids),max(ids)+1
    clip=render(root,proof,temp/'alpha.mp4',j,start,end,'AE_ALPHA_PROOF')
    return _matte_measure(frames(clip),start,j,v,ids,cores)

def stabilize(seq,params):
    """Stabilize a rigid body against its first pose before extracting wheel and belt measurements."""
    if 'body'not in params:
        yield from seq
        return
    reference=None
    for im in seq:
        gray=cv.cvtColor(im,cv.COLOR_BGR2GRAY)
        if reference is None:
            reference=gray
            mask=np.zeros_like(gray)
            for area in params['body']:crop(mask,area)[:]=255
            points=cv.goodFeaturesToTrack(gray,180,.012,5,mask=mask)
            require(points is not None and len(points)>=8,'车身取样纹理不足，请选用多处分离的固定装饰')
            yield im
        else:
            tracked,status,err=cv.calcOpticalFlowPyrLK(reference,gray,points,None,winSize=(23,23),maxLevel=4)
            require(tracked is not None and status is not None,'车身定位失败')
            good=(status.flatten()>0) & (err.flatten()<24)
            require(np.count_nonzero(good)>=6,'车身轮廓匹配不足')
            matrix,inliers=cv.estimateAffinePartial2D(tracked[good],points[good],method=cv.RANSAC,ransacReprojThreshold=1.6)
            require(matrix is not None and inliers is not None and inliers.sum()>=max(5,np.count_nonzero(good)*.55),'车体抖动或遮挡，无法可靠测量传动')
            require(.55<=np.linalg.norm(matrix[0,:2])<=1.8,'镜头尺度变化过大，需分段检查')
            yield cv.warpAffine(im,matrix,(gray.shape[1],gray.shape[0]))

def drive_visual(seq,v):
    wheel=[];belt=[];previous=None
    for im in stabilize(seq,v):
        if previous is not None:
            wheel.append(rotating(rotation_frame(previous,v['wheel']),rotation_frame(im,v['wheel']),int(v.get('max_angle',22))))
            belt.append(belt_motion(previous,im,v['belt'],int(v.get('max_step',9)),v.get('axis',0)))
        previous=im
    require(len(wheel)>=2,'传动比较至少要三帧')
    for data,sgn,label in [(wheel,v['direction'],'车轮'),(belt,v['belt_direction'],'履带')]:
        require(float(np.mean(np.array(data)*sgn>0))>=v.get('moving_fraction',.65),label+'相对车体静止或反向')
    return {'pairs':len(wheel),'wheel_degrees':float(np.median(wheel)),'belt_pixels':float(np.median(belt))}

def hide_specs(doc,r):
    v=r.get('visual',{});out=[]
    def off(cid,key):
        c=loc(doc,cid);l=find(c,key)
        out.append((c['id'],next(i for i,m in enumerate(c['layers'])if m is l)))
    if r['type']=='hit':off(r['comp'],r['effect'])
    if r['type']=='cast'and v:
        for s in r['slots']:off(s['card'],s['layer'])
    if r['type']=='skills' and v.get('verify_empty'):
        for s in r['slots']:off(s['icon'],s['art_layer'])if 'art'in s else off(s['card'],s['icon_layer'])
    if r['type']in ('badge','joint','phases')and v:
        for k in v['hide']:off(r['comp'],k)
    return sorted(set(out))

def hidden_copy(root,src,p,indices):
    """Disable layers by audited AE comp/layer identities on a test copy only."""
    info={'file':src.as_posix(),'hide':sorted(set(indices))}
    require(info['hide']and not (p/'hidden.aep').exists(),'没有需要隐藏的层或临时副本冲突')
    path=p/'hidden.aep'
    template=(HOME/'templates/witness.jsx').read_text('utf-8-sig')
    script=p/'hide.jsx';script.write_text(template.replace('/*INPUT*/',json.dumps(info,ensure_ascii=True)),encoding='utf-8-sig')
    require(invoke([host()/'AfterFX.com','-m','-r',script],root)==0 and path.exists()and b'HIDDEN_CHECK_'in path.read_bytes(),'无法生成隐藏图层对照')
    return path

def witness(root,src,p,j,doc,requests):
    require(requests,'没有需要隐藏的层')
    path=hidden_copy(root,src,p,(l for hid,nums in requests for l in hid))
    nums=sorted({f for hid,ns in requests for f in ns})
    groups=[]
    for n in nums:
        if not groups or n-groups[-1][-1]>max(j['fps']*1.3,35):groups.append([])
        groups[-1].append(n)
    output={}
    for idx,group in enumerate(groups):
        start=group[0];end=group[-1]+1
        clip=render(root,path,p/f'hidden-{idx}.mp4',j,start,end)
        for n,im in enumerate(frames(clip),start):
            if n in group:output[n]=im
    require(len(output)==len(nums),'隐藏层实测帧数不足')
    return output

def pixel_check(root,j,doc,src,clip,temp):
    def frame_ids(r):
        v=r.get('visual',{})
        if r['type']=='drive'and v:return list(range(r['start'],r['end']))
        if r['type']=='hit':return v.get('frames')or list(range(r['start'],min(r['start']+3,r['end'])))
        if r['type']=='skills':return sorted({e['frame']for e in v.get('icons',[])})
        return v.get('frames',[])
    tests=doc.get('checks',[])
    packed={};extra=[];skip=set()
    if 'combat'in doc.get('review',{}) or sum(r['type']=='hit'for r in tests)>=16:
        from combat import examine
        from isolate import checks_to_tasks,run,summarize
        from coordinates import Space
        space=Space(doc)
        report,signals=examine(doc,space)
        require(report['state']!='fail',report.get('error','联动失败'))
        chosen=[(i,r) for i,r in enumerate(tests)if r['type']in ('hit','phases','joint') and frame_ids(r)]
        selected=checks_to_tasks(doc,chosen,space)
        res,batches=run(root,j,space,src,clip,temp,selected+signals)
        packed={v['rule']:v for v in summarize(res)}
        for i,r in chosen:
            key=CODES[r['type']]+'-'+str(i+1)
            require(key in packed,'丢失关层验收项 '+key)
            skip.add(i)
        ordered={CODES[r['type']]+'-'+str(i+1)for i,r in chosen}
        extra=[val for k,val in packed.items()if k not in ordered]
        if batches:
            extra.append(dict(rule='独立关层',state='pass',frames=[],batches=batches))
        if report['state']=='partial':
            extra.append(dict(rule='R17',state='manual',frames=sorted({e['frame']for e in report['fire']['events']}),
                              reason=report['limit']))
    nums={f for i,r in enumerate(tests)if i not in skip for f in frame_ids(r)}
    require(all(0<=f<j['frames']for f in nums),'视觉取样帧越界')
    require(len(nums)*j['width']*j['height']*6<1800*1024**2,'取样内存过高，请分段检查')
    seen={k:im for k,im in enumerate(frames(clip))if k in nums} if nums else {}
    require(len(seen)==len(nums),'原始输出缺少取样帧')
    # Only identical hiding sets can share a baseline, even when sample times differ.
    batches=[];baseline={}
    for idx,r in enumerate(tests):
        if idx in skip:continue
        ids=frame_ids(r);turnoff=hide_specs(doc,r)
        if not ids or not turnoff:continue
        for batch in batches:
            if all(turnoff==other[1]for other in batch):break
        else:batch=[];batches.append(batch)
        batch.append((idx,turnoff,ids))
    for n,batch in enumerate(batches):
        p=temp/f'witness{n}';p.mkdir()
        baseline.update({(i,f):im for f,im in witness(root,src,p,j,doc,[(hidden,indices)for _,hidden,indices in batch]).items()
            for i,_,indices in batch if f in indices})
    assets={x['id']:x for x in doc['assets']}
    results=[]
    for i,r in enumerate(tests):
        k=r['type'];v=r.get('visual',{});ids=frame_ids(r)
        rec={'rule':CODES[k]+'-'+str(i+1),'frames':ids,'state':'manual' if not ids else 'pass'}
        if i in skip:
            results.append(packed[rec['rule']]);continue
        results.append(rec)
        if not ids:continue
        try:
            if k=='hit':
                rec['deviation_px']=[visual_hit(seen[f],baseline[i,f],expected_hit(doc,r,f),v.get('tolerance_px',max(3.5,r['tolerance_px'])),v.get('radius',64))for f in ids]
            if k in ('cast','badge','joint','phases'):
                inside=[region_diff(seen[f],baseline[i,f],box)for box in v['inside'] for f in ids]
                require(inside and min(inside)>=v.get('min_inside',6),'必要对象未在指定区域显现')
                rec['min_inside']=round(min(inside),3)
                if k=='badge' or (k in ('joint','phases')and v.get('outside')):
                    outside=[region_diff(seen[f],baseline[i,f],box)for box in v['outside']for f in ids]
                    require(outside and max(outside)<=v.get('max_outside',5),'保护区域与隐藏图层后的底图不一致')
                    rec['max_outside']=round(max(outside),3)
                    if k=='badge' and v.get('alpha'):
                        cores=None
                        if v.get('auto_opaque') and 'opaque' not in v:
                            cores={f:opaque_cores(seen[f],baseline[i,f],v['inside']) for f in ids}
                        rec['alpha']=matte_proof(root,j,doc,src,temp/f'matte{i}',r,ids,cores)
            if k=='drive':rec['motion']=drive_visual((seen[f]for f in ids),v)
            if k=='skills':
                scores=[]
                for e in v['icons']:
                    asset=contained(src.parent,'Media/'+assets[e['asset']]['path'])
                    img=cv.imdecode(np.fromfile(str(asset),np.uint8),cv.IMREAD_COLOR)
                    require(img is not None,'画芯不可读')
                    scores.append(icon(seen[e['frame']],img,e['box'],v.get('minimum',.83)))
                    if v.get('verify_empty'):
                        piece=crop(baseline[i,e['frame']],e['box'])
                        h,w=piece.shape[:2];core=piece[h//4:3*h//4,w//4:3*w//4]
                        require(float(core.std(axis=(0,1)).mean())<v.get('empty_std',12),'隐藏画芯后仍疑似有旧图')
                rec['min_correlation']=min(scores)
        except (KeyError,ValueError,TypeError,IndexError,cv.error)as ex:rec.update(state='fail',reason=str(ex))
    results.extend(extra)
    if 'facing'in doc.get('review',{}):
        from actors import require_pass,direction_review
        from poses import scan
        expected=require_pass(doc)['facing']
        row=direction_review(expected)
        matches=scan(doc,src.parent/'Media',clip)
        row['pixel_evidence']=matches
        row['pixel_alerts']=matches['alerts']
        row['frames']=sorted(set(row['frames'])|set(matches['alerts']))
        # Always see the actual switch and adjacent poses, including partly occluded turns.
        row['state']='manual'if row['frames'] or row['local_only'] or matches['state']=='manual'else'pass'
        results.append(row)
    return results

