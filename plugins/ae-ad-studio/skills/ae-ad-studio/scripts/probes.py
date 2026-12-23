"""Data-only screen probes. Compare independently decoded frames. Intervals are always [start,end)."""
from itertools import zip_longest
from analysis import frames
from core import require, Problem, fingerprint
from timeline import vec, numeric
import relocalize
import cv2 as cv
import numpy as np
import math

CODES={'event':'R06','landmark':'R07','shake':'R08'}
CHANNELS={'R':2,'G':1,'B':0}
CHANNELS_ALLOWED=set(CHANNELS)|{a+'-'+b for a in CHANNELS for b in CHANNELS if a!=b}

def bounded(v,low,high):
    return numeric(v)and low<=v<=high

def rect(v,j,minimum=1):
    return (vec(v,4) and all(type(k)is int for k in v) and min(v[:2])>=0 and min(v[2:])>=minimum
            and v[0]+v[2]<=j['width'] and v[1]+v[3]<=j['height'])

def validate_bands(bands):
    require(isinstance(bands,list) and 1<=len(bands)<=12,'颜色条件应为非空数组')
    for group in bands:
        require(isinstance(group,dict) and group and set(group)<=CHANNELS_ALLOWED,'颜色条件须用 R、G、B 或通道差')
        for channel,q in group.items():
            require(vec(q,2) and (-255 if '-'in channel else 0)<=q[0]<=q[1]<=255,'通道范围非法 '+channel)

def mask(image,bands):
    planes=cv.split(image.astype(np.int16))
    result=np.zeros(image.shape[:2],dtype=bool)
    for group in bands:
        m=np.ones_like(result)
        for channel,(low,high) in group.items():
            v=planes[CHANNELS[channel[0]]]
            if '-'in channel:v=v-planes[CHANNELS[channel[2]]]
            m&=(v>=low)&(v<=high)
        result|=m
    return result.astype('uint8')

def interval(q,j):
    return vec(q,2) and all(type(k)is int for k in q) and 0<=q[0]<q[1]<=j['frames']

def validate(j,probes):
    require(isinstance(probes,list) and len(probes)<=512,'画面测量须为数组且不超过 512 项')
    names=set()
    for p in probes:
        require(isinstance(p,dict),'画面检查项格式错误')
        label=p.get('name');kind=p.get('type')
        require(isinstance(label,str) and label.strip() and len(label)<=120 and label not in names,'测量名称为空或重复')
        names.add(label)
        require(kind in CODES,'未知画面检查 '+str(kind))
        possible={'name','type','note'}
        if kind!='shake':validate_bands(p['bands'])
        if kind!='landmark':
            require(interval(p['range'],j)and rect(p['box'],j,8 if kind=='shake'else 1),'测量帧段或区域越界 '+label)
            possible.update(('range','box'))
        if kind=='event':
            possible.update(('bands','min_pixels','tolerance_frames','edge','expected','reason'))
            require(type(p['min_pixels'])is int and 1<=p['min_pixels']<=p['box'][2]*p['box'][3],'阈值像素数非法 '+label)
            require(type(p.get('tolerance_frames',0))is int and 0<=p.get('tolerance_frames',0)<p['range'][1]-p['range'][0],'帧容差异常')
            require(p.get('edge','runs') in ('runs','first_on','last_off'),'事件类型未知')
            if 'expected'in p:
                runs=p['expected']
                require(isinstance(p.get('reason'),str) and p['reason'].strip() and isinstance(runs,list) and p.get('edge','runs')=='runs','改写参考时点需说明依据并使用完整区间')
                require(all(interval(k,j) and p['range'][0]<=k[0] and k[1]<=p['range'][1] for k in runs)and
                        all(a[1]<b[0]for a,b in zip(runs,runs[1:])),'目标区间重叠、未合并或越界')
        if kind in ('shake','landmark'):
            possible.add('tolerance_px')
            require(bounded(p['tolerance_px'],0,max(j['width'],j['height'])*.2),'像素容差非法')
        if kind=='shake':
            possible.update(('search','minimum','unique'))
            require(p['range'][1]-p['range'][0]>=2 and type(p.get('search',20))is int and 1<=p.get('search',20)<=512
                    and bounded(p.get('minimum',.75),.1,1) and bounded(p.get('unique',.012),0,1),'背景跟踪配置不合法')
        if kind=='landmark':
            possible.update(('samples','bands','mode','min_fraction','search'))
            require(isinstance(p['samples'],list) and p['samples'] and all(vec(x,3)and type(x[0])is int and 0<=x[0]<j['frames']
                    and 0<=x[1]<j['width'] and 0<=x[2]<j['height'] for x in p['samples']),'目标采样点越界')
            require(len({tuple(x)for x in p['samples']})==len(p['samples']),'目标采样点重复')
            require(bounded(p.get('min_fraction',1),.01,1)and type(p['search'])is int and 1<=p['search']<=512,'定位搜索范围无效')
            if p['mode']=='ring':
                possible.update(('radii','minimum'))
                radii=p['radii']
                require(vec(radii,2)and 0<=radii[0]<radii[1]<=min(512,min(j['width'],j['height'])/2)
                        and bounded(p.get('minimum',.5),.1,1),'圆环半径或最低置信度异常')
            elif p['mode']in ('edge','moving_disk'):
                possible.update(relocalize.shape_fields(p,j))
            elif p['mode']=='component':
                if 'rescan'in p:
                    possible.add('rescan')
                    relocalize.check_second(p)
                possible.update(('window','size','min_area','point'))
                w=p['window'];s=p['size']
                require(vec(w,4) and all(type(k)is int for k in w) and min(w[2:])>=2 and vec(s,2) and 1<=s[0]<=s[1]
                        and p.get('point','center')in ('center','top_left') and type(p['min_area'])is int and 0<p['min_area']<=w[2]*w[3],'目标连通域参数异常')
            else:raise Problem('未识别的地标类型')
        require(not set(p)-possible,'测量存在未知字段 '+str(sorted(set(p)-possible)))
    return [dict(rule=CODES[p['type']],name=p['name'],state='pending')for p in probes]

def runs(ids):
    groups=[]
    for i in ids:
        if not groups or groups[-1][1]!=i:groups.append([i,i+1])
        else:groups[-1][1]+=1
    return groups

def event_result(p,measurements):
    ref,out=[runs([f for f,*v in measurements if v[k]>=p['min_pixels']])for k in range(2)]
    target=p.get('expected',ref)
    tol=p.get('tolerance_frames',0)
    edge=p.get('edge','runs')
    result=dict(state='pass',reference=ref,output=out,tolerance_frames=tol,edge=edge)
    if 'type'in p:result.update(signal_trace=measurements,min_pixels=p['min_pixels'])
    if 'expected'in p:result.update(expected=target,reason=p['reason'])
    if not target and 'expected'not in p:
        return dict(result,state='manual',reason='参考区域未检测到预期事件')
    if edge=='runs' and ref==[p['range']] and 'expected'not in p:
        return dict(result,state='manual',reason='取样范围内参考信号恒定，无法确定事件边缘')
    if edge=='runs':
        errs=[x-y for a,b in zip(out,target)for x,y in zip(a,b)]
        bad=len(out)!=len(target) or any(abs(k)>tol for k in errs)
        result.update(edge_errors_frames=errs,extra_or_missing=len(out)-len(target))
    else:
        i=0 if edge=='first_on' else -1
        if target[i][i]==p['range'][i]:
            return dict(result,state='manual',reason='取样窗口未覆盖信号切换的两侧')
        if not out or out[i][i]==p['range'][i]:return dict(result,state='fail',reason='输出缺少对应的信号切换')
        delta=out[i][i]-target[i][i]
        bad=abs(delta)>tol
        result.update(edge_errors_frames=[delta])
    if bad:result.update(state='fail',reason='事件数量或切换时刻超出约定')
    return result

def anchor_measure(gray,template,box,search=20,minimum=.75,unique=.012):
    """One fixed anchor for a whole shot. A low score, edge hit or repeating texture is not a zero."""
    x,y,w,h=box
    if template.std()<4:return None
    left,top=max(0,x-search),max(0,y-search)
    roi=gray[top:y+h+search,left:x+w+search]
    field=cv.matchTemplate(roi,template,cv.TM_CCOEFF_NORMED)
    _,score,_,(u,v)=cv.minMaxLoc(field)
    a,b=left+u-x,top+v-y
    if score<minimum or max(abs(a),abs(b))>=search or field.size<=1:return None
    field[max(v-3,0):v+4,max(u-3,0):u+4]=-1
    if score-float(field.max())<unique:return None
    return [int(a),int(b),round(score,5)]

def landmark(im,p,px,py,diagnostic=None):
    x,y=round(px),round(py)
    if p['mode']=='ring':
        inner,outer=p['radii'];r=math.ceil(outer)
        v,u=np.ogrid[-r:r+1,-r:r+1]
        templ=(((u*u+v*v)>inner**2)&((u*u+v*v)<outer**2)).astype(np.uint8)*255
        n=p['search'];sz=n+r
        x0=max(0,x-sz);y0=max(0,y-sz)
        dst=mask(im[y0:y+sz+1,x0:x+sz+1],p['bands'])*255
        top,left=y0-y+sz,x0-x+sz
        seg=cv.copyMakeBorder(dst,top,2*sz+1-top-dst.shape[0],left,2*sz+1-left-dst.shape[1],cv.BORDER_CONSTANT,value=0)
        field=cv.matchTemplate(seg,templ,cv.TM_CCOEFF_NORMED)
        _,score,_,(a,b)=cv.minMaxLoc(field)
        if score<p.get('minimum',.5) or max(abs(a-n),abs(b-n))>=n:return None
        field[max(0,b-2):b+3,max(0,a-2):a+3]=-1
        if score-float(field.max())<.01:return None
        return [x+a-n,y+b-n,round(score,4)]
    dx,dy,w,h=p['window'];l=x+dx;t=y+dy
    if l<0 or t<0 or l+w>im.shape[1] or t+h>im.shape[0]:return None
    _,_,stats,cent=cv.connectedComponentsWithStats(mask(im[t:t+h,l:l+w],p['bands']))
    options=[];density={}
    lo,hi=p['size']
    for i,(a,b,c,d,area)in enumerate(stats[1:],1):
        if area<p['min_area'] or min(c,d)<lo or max(c,d)>hi:continue
        if l+a<=0 or t+b<=0 or l+a+c>=im.shape[1]or t+b+d>=im.shape[0]:continue
        if 'rescan'in p and not p['rescan'].get('preserve') and (a==0 or b==0 or (p.get('point')!='top_left'and (a+c==w or b+d==h))):continue
        u,v=(a,b)if p.get('point')=='top_left'else cent[i]
        point=[round(float(u+l),3),round(float(v+t),3)]
        dist=math.dist(point,[px,py])
        if dist<p['search']:
            options.append((dist,[*point,int(area)]))
            density[tuple(point)]=float(area)/(int(c)*int(d))
    options.sort()
    if not options or (len(options)>1 and options[1][0]-options[0][0]<.75):return None
    if diagnostic is not None:diagnostic['fill']=round(density[tuple(options[0][1][:2])],6)
    return options[0][1]

def position_result(p,rows):
    diffs=[(row['px'],row['frame']) for row in rows if row['px']is not None]
    missed=[row['frame'] for row in rows if row['px']is None]
    nref=sum(row['reference']is not None for row in rows)
    worst=max(diffs,default=(None,None))
    result=dict(samples=len(rows),measured=len(diffs),reference_measured=nref,unmeasured=missed,measurements=rows,
                max_px=worst[0],worst_frame=worst[1],tolerance_px=p['tolerance_px'],state='pass')
    rescans=[q for q in rows if 'primary'in q]
    if rescans:
        absent=[q for q in rescans if q['primary']['reason']=='missed']
        result.update(initial_measured=len(rows)-len(absent),retry_frames=[q['frame']for q in rescans],
                      recovered=sum(q['px']is not None for q in absent),crosschecks=len(rescans)-len(absent))
    if diffs:
        values=[d for d,f in diffs]
        result.update(median_px=round(float(np.median(values)),3),p90_px=round(float(np.percentile(values,90)),3))
    if diffs and worst[0]>p['tolerance_px']:result.update(state='fail',reason='位置或背景平移偏差超标')
    elif p['type']=='landmark' and nref and len(diffs)<nref*p.get('min_fraction',1):
        result.update(state='fail',reason='可识别的参考点在成片中缺失过多')
    elif missed:result.update(state='manual',reason='有遮挡、越界或置信度不足，仅报告可测帧')
    return result

def measure(j,probes,left,right):
    validate(j,probes)
    if not probes:return []
    selected={};rows=[[]for p in probes];bases={}
    for i,p in enumerate(probes):
        if p['type']=='landmark':
            for f,x,y in p['samples']:selected.setdefault(f,[]).append((i,(x,y)))
        else:
            for f in range(*p['range']):selected.setdefault(f,[]).append((i,None))
    blanks={f for p in probes for f in p.get('clean',[])}
    clean={}
    if blanks:
        require(len(blanks)*j['width']*j['height']*6<=512*1024**2,'底图占用较大，请分批复测')
        for f,pair in enumerate(zip_longest(frames(left),frames(right))):
            if f in blanks:
                require(all(x is not None for x in pair),'缺少指定背景帧')
                clean[f]=[x.copy()for x in pair]
            if f>=max(blanks):break
        require(set(clean)==blanks,'干净背景帧不完整')
    count=0
    for f,images in enumerate(zip_longest(frames(left),frames(right))):
        require(all(im is not None and im.shape[:2]==(j['height'],j['width'])for im in images),'解码数量或成片画幅不符')
        count+=1
        if f not in selected:continue
        grays=None
        for idx,point in selected[f]:
            p=probes[idx]
            if p['type']=='event':
                x,y,w,h=p['box']
                rows[idx].append([f,*[int(mask(im[y:y+h,x:x+w],p['bands']).sum())for im in images]])
                continue
            initial=None;confirm=None
            if p['type']=='landmark':
                if p['mode']=='edge':
                    values=[relocalize.edge(im,p,*point)for im in images]
                elif p['mode']=='moving_disk':
                    values=[relocalize.disk(im,p,*point,[clean[t][side]for t in p['clean']])
                            for side,im in enumerate(images)]
                else:
                    diagnostic=[{},{}]
                    values=[landmark(im,p,*point,info)for im,info in zip(images,diagnostic)]
                    if 'rescan'in p:
                        settings=p['rescan']
                        again=[relocalize.silhouette(im,p,*point)for im in images]
                        if all(again):confirm=round(math.dist(again[0][:2],again[1][:2]),5)
                        reason=None
                        if not all(values):reason='missed'
                        elif any(info.get('fill',1)<settings.get('min_fill',0)for info in diagnostic):
                            reason='sparse'
                        elif settings.get('crosscheck') and confirm is not None and confirm>p['tolerance_px'] and (
                                math.dist(values[0][:2],values[1][:2])<=p['tolerance_px']):
                            reason='disagree'
                        if reason:
                            initial={'reference':values[0],'output':values[1],'recheck':again,
                                     'reason':reason,'quality':diagnostic}
                            if all(again):values=again
                            elif reason=='sparse' or not any(values):values=again
                            # Never pair a primary coordinate on one side with a different landmark on the other.
            else:
                if grays is None:grays=[cv.cvtColor(im,cv.COLOR_BGR2GRAY)for im in images]
                x,y,w,h=p['box']
                if f==p['range'][0]:bases[idx]=[g[y:y+h,x:x+w].copy()for g in grays]
                values=[anchor_measure(g,t,p['box'],p.get('search',20),p.get('minimum',.75),p.get('unique',.012))
                        for g,t in zip(grays,bases[idx])]
            dist=round(math.dist(values[0][:2],values[1][:2]),5)if all(values)else None
            item={'frame':f,'reference':values[0],'output':values[1],'px':dist}
            if initial is not None:item['primary']=initial
            if confirm is not None:item['alternate_px']=confirm
            if point:item['seed']=list(point)
            rows[idx].append(item)
    require(count==j['frames'],'抽检视频帧数和项目不一致')
    results=[]
    for p,trace in zip(probes,rows):
        metrics=event_result(p,trace) if p['type']=='event'else position_result(p,trace)
        results.append(dict(rule=CODES[p['type']],name=p['name'],definition=fingerprint(p),**metrics))
    return results

def summarize(results):
    return [{k:v for k,v in r.items() if k not in ('measurements','unmeasured','definition','samples','retry_frames','signal_trace')} |
            ({'unmeasured_count':len(r['unmeasured']),'samples':r['samples']} if 'unmeasured'in r else {})for r in results]

