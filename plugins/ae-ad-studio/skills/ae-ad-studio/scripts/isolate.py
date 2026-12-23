"""Independent AE layer-off proofs. Separate simultaneous impacts, reuse only non-interfering sets."""
from collections import defaultdict
import json,math,uuid
import cv2 as cv
import numpy as np
from core import HOME,require,Problem,sha
from coordinates import Space
from analysis import frames

def pack_tasks(space,tasks):
    # Each key is an actual layer identified by its comp ID and zero-based source slot.
    spans=space.exposures()
    groups=defaultdict(set)
    for task in tasks:
        f=task['frame']
        require(type(f)is int and 0<=f<space.n,'关层检查帧越界')
        key=tuple(sorted(set(tuple(v)for v in task['hide'])))
        require(key and all(k in spans for k in key),'找不到被测图层')
        require(any(spans[k]>>f & 1 for k in key),'被测图层与主片时间不相交 F'+str(f))
        if any(k in task for k in ('point','signal','parts')):
            require(len(key)==1 and space.sole(*key[0],f),
                    '独立取样需要恰好一个生效实例，请把同时出现的被测层放到不同合成 '+task['rule']+' F'+str(f))
        groups[key].add(f)
    lanes=[];number={};queue=defaultdict(list)
    for key in sorted(groups,key=lambda row:(-len(groups[row]),row)):
        used=sum(1<<f for f in groups[key])
        live=0
        for k in key:live|=spans[k]
        # One-frame guard on either side accounts for shutter samples.
        live|=(live<<1)|(live>>1)
        for i,lane in enumerate(lanes):
            if used&lane['live'] or live&lane['used']:continue
            break
        else:
            i=len(lanes);lane={'live':0,'used':0,'off':set()};lanes.append(lane)
        lane['live']|=live;lane['used']|=used;lane['off'].update(key)
        number[key]=i+1
    for task in tasks:
        key=tuple(sorted(set(tuple(v)for v in task['hide'])))
        queue[task['frame'],number[key]].append(task)
    require(queue,'没有可测的画面')
    # Retain unaltered reference frames on the same reel to detect time/scale/codec errors.
    unique=sorted({f for f,_ in queue})
    for f in {unique[0],unique[len(unique)//2],unique[-1]}:queue[f,0]=[]
    variants=[];switches=0
    for lane in lanes:
        touched=set();instructions=[];switches+=len(lane['off'])
        for cid in reversed(space.order):
            c=space.cs[cid];updates=[]
            for idx,l in enumerate(c['layers']):
                if (cid,idx)in lane['off']:updates.append([idx,None])
                elif l.get('src')in touched:updates.append([idx,l['src']])
            if updates:
                instructions.append(dict(comp=cid,n=len(c['layers']),changes=updates))
                touched.add(cid)
        require(space.main in touched,'检测合成未挂接')
        variants.append(instructions)
    ordered=sorted(queue)
    segments=[]
    for f,num in ordered:
        if segments and segments[-1][0]==num and segments[-1][1]+segments[-1][2]==f:segments[-1][2]+=1
        else:segments.append([num,f,1])
    return dict(alternatives=variants,switched=switches,segments=segments,frames=len(ordered)),[(f,lane,queue[f,lane])for f,lane in ordered]

def build_reel(root,j,space,source,folder,job):
    from ae_host import host,invoke,render
    token=uuid.uuid4().hex[:12]
    spec=dict(job,master=space.main,w=j['width'],h=j['height'],fps=j['fps'],
              name='AS_PROBE_'+token,marker='AS_REEL_'+token,file=source.as_posix())
    script=folder/'measure.jsx'
    path=folder/'separate.aep'
    body=(HOME/'templates/isolate.jsx').read_text('utf-8-sig')
    require(not script.exists()and not path.exists(),'禁止覆盖已有工作区')
    script.write_text(body.replace('/*INPUT*/',json.dumps(spec,ensure_ascii=True,allow_nan=False)),encoding='utf-8-sig')
    rc=invoke([host()/'AfterFX.com','-m','-r',script],root)
    require(rc==0 and path.is_file()and spec['marker'].encode('ascii')in path.read_bytes(),'无法完成独立关层 '+str([f.stem for f in folder.glob('ERROR*.aep')]))
    return render(root,path,folder/'separate.mp4',{**j,'frames':job['frames']},comp=spec['name'])

def measure_frame(task,a,b):
    from vision import visual_hit,region_diff
    f=task['frame']
    result={'frame':f,'rule':task['rule'],'state':'pass'}
    try:
        if 'point'in task:
            result['point']=task['point']
            result['deviation_px']=visual_hit(a,b,task['point'],task['tolerance_px'],task['radius'])
        elif 'parts'in task:
            result['characters']=[]
            for x,y,w,h,minimum in task['parts']:
                patch=a[y:y+h,x:x+w]
                delta=cv.absdiff(patch,b[y:y+h,x:x+w]).max(axis=2)
                bright=cv.cvtColor(patch,cv.COLOR_BGR2GRAY)>=task['min_luma']
                result['characters'].append(int(np.count_nonzero((delta>=task['contrast'])&bright)))
            for index,(observed,part) in enumerate(zip(result['characters'],task['parts']),1):
                require(observed>=part[4],f'字符区 {index} 可见像素 {observed}，需要 {part[4]}')
        elif 'signal'in task:
            # Muzzle/beam pickup: geometry of the flash is asymmetric, so measure signal, not its centroid.
            x,y=map(round,task['signal'])
            r=task['radius'];h,w=a.shape[:2]
            require(0<=x<w and 0<=y<h,'发射采样超出画面')
            diff=cv.absdiff(a[max(0,y-r):y+r+1,max(0,x-r):x+r+1],b[max(0,y-r):y+r+1,max(0,x-r):x+r+1])
            result['pixels']=int(np.count_nonzero(diff.max(axis=2)>24))
            result['point']=task['signal']
            require(result['pixels']>=task.get('minimum',6),'枪口或弹芯缺少独立像素响应')
        else:
            inside=[region_diff(a,b,box) for box in task['inside']]
            outside=[region_diff(a,b,box) for box in task.get('outside',[])]
            result.update(min_inside=round(min(inside),3),max_outside=round(max(outside,default=0),3))
            require(inside and min(inside)>=task.get('min_inside',6),'指定图层在检查区不可见')
            require(not outside or max(outside)<=task.get('max_outside',5),'关层影响保护区')
    except (ValueError,KeyError,IndexError,TypeError,cv.error)as ex:result.update(state='fail',reason=str(ex))
    return result

def streams(base,quiet,queue):
    """Both streams advance monotonically; keep only the current frame, even on long takes."""
    at=-1;normal=None;records=[];controls=[]
    for f,lane,events in queue:
        while at<f:
            normal=next(base,None);at+=1
        hidden=next(quiet,None)
        require(normal is not None and hidden is not None and normal.shape==hidden.shape,'关层片与成片尺寸不符或帧数不足')
        if not lane:
            err=float(cv.absdiff(normal,hidden).mean())
            controls.append([f,round(err,5)])
            require(err<8,'关层基准帧与成片不一致 F'+str(f))
        else:
            for item in events:records.append(measure_frame(item,normal,hidden))
    require(next(quiet,None)is None,'关层片含额外画面')
    return records,controls

def run(root,j,space,source,single,temp,tasks):
    if not tasks:return [],[]
    original=sha(source)
    jobs=[];results=[]
    def one(batch):
        spec,q=pack_tasks(space,batch)
        if len(spec['alternatives'])>48 or spec['frames']>720:
            mid=len(batch)//2
            require(mid,'关层批次无法拆分')
            one(batch[:mid]);one(batch[mid:]);return
        folder=temp/('batch-'+str(len(jobs)));folder.mkdir()
        clip=build_reel(root,j,space,source,folder,spec)
        left=frames(single);right=frames(clip)
        try:records,control=streams(left,right,q)
        finally:left.close();right.close()
        require(len(records)==len(batch)and sha(source)==original,'关层验证过程中源文件或采样量变化')
        results.extend(records)
        jobs.append(dict(requested=len(batch),layers=spec['switched'],lanes=len(spec['alternatives']),
                         frames=spec['frames'],controls=control))
    one(sorted(tasks,key=lambda r:r['frame']))
    return results,jobs

def checks_to_tasks(doc,checks,space):
    from vision import hide_specs,expected_hit
    from rules import CODES
    tasks=[]
    for i,r in checks:
        v=r.get('visual',{});k=r['type'];tag=CODES[k]+'-'+str(i+1)
        ids=v.get('frames')
        if k=='hit' and not ids:ids=list(range(r['start'],min(r['start']+3,r['end'])))
        if not ids or k not in ('hit','phases','joint'):continue
        require(len(set(ids))==len(ids),'重复采样帧 '+tag)
        hidden=hide_specs(doc,r)
        for f in ids:
            t=dict(rule=tag,frame=f,hide=hidden)
            if k=='hit':
                cfg=doc.get('review',{}).get('combat')
                if 'placement'in r or (cfg and cfg.get('mode','linked')=='linked'):
                    path=space.prefix(r['comp'],r.get('placement'))+(r['target'],)
                    point=space.position(path,f,r.get('offset',[0,0]))
                else:point=expected_hit(doc,r,f)
                t.update(point=point,tolerance_px=v.get('tolerance_px',max(3.5,r['tolerance_px'])),radius=v.get('radius',64))
            else:t.update({k:v[k]for k in ('inside','outside','min_inside','max_outside')if k in v})
            tasks.append(t)
    return tasks

def summarize(rows):
    table={}
    for r in rows:
        dst=table.setdefault(r['rule'],dict(rule=r['rule'],state='pass',frames=[],samples=[]))
        dst['frames'].append(r['frame'])
        dst['samples'].append({k:v for k,v in r.items()if k!='rule'})
        if r['state']!='pass':
            dst['state']='fail'
            dst.setdefault('reason','F'+str(r['frame'])+' '+r['reason'])
        if 'deviation_px'in r:dst.setdefault('deviation_px',[]).append(r['deviation_px'])
        if 'min_inside'in r:
            dst['min_inside']=min(dst.get('min_inside',255),r['min_inside'])
            dst['max_outside']=max(dst.get('max_outside',0),r['max_outside'])
    return list(table.values())
