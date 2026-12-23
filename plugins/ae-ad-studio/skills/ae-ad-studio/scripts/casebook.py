"""Frame-accurate evidence for Codex. Decisions and measurements stay separate."""
from core import require,sha,read,dump,write,fingerprint,contained,absolute,link
from itertools import zip_longest
from analysis import frames
import cv2 as cv
import numpy as np
import json, re

def crop_box(j,xy=None,box=None):
    w,h=j['width'],j['height']
    if xy is not None:
        x,y=xy
        width=min(w,max(144,round(.30*min(w,h))));height=min(h,round(width*.83))
    elif box is not None:
        x,y,width,height=box;x+=width/2;y+=height/2
        width=min(w,max(width+48,160));height=min(h,max(height+40,124))
    else:return [0,0,w,h]
    return [min(max(round(x-width/2),0),w-width),min(max(round(y-height/2),0),h-height),width,height]

def tasks(j,specs,initial,final=None,edits=(),extra=(),warnings=None):
    """One row per distinct event or location. Same-frame, different targets remain separate."""
    queue={}
    def add(name,f,tag,box,seed=(),**data):
        require(type(f)is int and 0<=f<j['frames'],'复核帧超界')
        key=(name,f,tuple(seed))
        job=queue.setdefault(key,dict(name=name,frame=f,reasons=[],box=box,seed=list(seed)))
        ox,oy,ow,oh=job['box'];nx,ny,nw,nh=box
        left=min(ox,nx);top=min(oy,ny)
        job['box']=[left,top,max(ox+ow,nx+nw)-left,max(oy+oh,ny+nh)-top]
        if tag not in job['reasons']:job['reasons'].append(tag)
        job.update(data)
    byname={p['name']:p for p in specs}
    for stage,measurements in [('before',initial),('after',final or [])]:
        for rec in measurements:
            p=byname[rec['name']]
            if 'measurements'in rec:
                for m in rec['measurements']:
                    f=m['frame'];seed=m.get('seed',[])
                    bad=m['px'] is not None and m['px']>rec['tolerance_px']
                    changed=any(v['frame']==f and v['probe']==p['name']for v in edits)
                    key=(p['name'],f,tuple(seed))
                    if key not in queue and m['px']is not None and not bad and 'primary'not in m and not changed:continue
                    tag='missing' if m['px'] is None else 'offset'if bad else 'rescan'if 'primary'in m else 'checked'
                    xy=seed or None
                    points=[q[:2]for q in (m['reference'],m['output']) if q]
                    if p.get('type')=='shake':near=crop_box(j,box=p['box'])
                    elif points:
                        xs,ys=zip(*points)
                        near=crop_box(j,box=[min(xs)-38,min(ys)-32,max(xs)-min(xs)+76,max(ys)-min(ys)+64])
                    else:near=crop_box(j,xy,p.get('box'))
                    add(p['name'],f,stage+'_'+tag,near,seed,**{stage:m,'tolerance_px':rec['tolerance_px']})
            elif rec['state']in ('manual','fail') or (stage=='after' and any(k[0]==p['name']for k in queue)):
                # Do not sample only the first difference: include every frame of the challenged interval.
                pixels={n:(x,y)for n,x,y in rec.get('signal_trace',[])}
                for f in range(*p['range']):
                    flags={}
                    if p['type']=='event':
                        from adjust import visible
                        flags['reference_visible']=visible(rec['reference'],f)
                        flags[stage+'_visible']=visible(rec['output'],f)
                        if f in pixels:
                            flags.update(min_pixels=rec['min_pixels'],reference_pixels=pixels[f][0])
                            flags[stage+'_pixels']=pixels[f][1]
                    add(p['name'],f,stage+'_'+rec['state'],crop_box(j,box=p.get('box')),**flags)
    for a,b in extra:
        require(0<=a<b<=j['frames'],'附加复核范围越界')
        for f in range(a,b):add('补查画面',f,'context',crop_box(j))
    for label,ids in (warnings or {}).items():
        for f in ids:add(label,f,'picture',crop_box(j))
    jobs=sorted(queue.values(),key=lambda r:(r['frame'],r['name'],r['seed']))
    for i,row in enumerate(jobs):row['id']='Q%04d'%(i+1)
    return jobs

def tile(im,rect,width,height):
    x,y,w,h=rect
    im=im[y:y+h,x:x+w]
    scale=min(width/w,height/h)
    w=max(1,round(scale*w));h=max(1,round(scale*h))
    pic=cv.resize(im,(w,h),interpolation=cv.INTER_AREA if scale<=1 else cv.INTER_CUBIC)
    top=(height-h)//2;left=(width-w)//2
    return cv.copyMakeBorder(pic,top,height-h-top,left,width-w-left,cv.BORDER_CONSTANT,value=(24,22,20))

def boards(where,j,paths,jobs,detail=()):
    """Stream in order with three frame sets resident, even on multi-minute footage."""
    require(len(paths) in (2,3),'请提供参考、基线及可选修订')
    focus=set(detail)
    require(all(type(f)is int and 0<=f<j['frames']for f in focus)and focus<={k['frame']for k in jobs},'原尺寸证据需对应实际复核帧')
    if not jobs:return {}
    bytime={}
    for k in jobs:bytime.setdefault(k['frame'],[]).append(k)
    triplet=len(paths)==3
    shades=[(253,204,68),(84,167,251),(154,230,92)]
    labels=['REFERENCE','AE BEFORE','AE FIX']if triplet else ['REFERENCE','AE']
    ng=3 if triplet else 2
    strip=146 if triplet else 194
    row_height=159;prefix=114;heading=44
    footer=10;lines=7
    ww=prefix+3*(ng*strip+(ng-1)*3+14)+4
    def txt(im,s,x,y,scale,color=(247,244,238),weight=1):
        cv.putText(im,s,(x,y),cv.FONT_HERSHEY_SIMPLEX,scale,color,weight,cv.LINE_AA)
    manifest={};canvas=None;recent={};done=0
    def draw(f):
        nonlocal done,canvas
        if f in focus:
            filename='frame-%06d.png'%f
            filepath=contained(where,filename)
            ok,data=cv.imencode('.png',np.concatenate(recent[f],axis=1))
            require(ok,'不能生成原尺寸对照')
            with filepath.open('xb')as fp:fp.write(data.tobytes())
            manifest[filename]=sha(filepath)
            for row in bytime[f]:row['detail']=filename
        for row in bytime.get(f,[]):
            ix=done%lines
            if not ix:
                canvas=np.full((heading+row_height*lines+footer,ww,3),(37,31,26),np.uint8)
                txt(canvas,'FRAME',13,27,.51)
            h=heading+ix*row_height
            x=prefix
            if ix%2:canvas[h:h+row_height,:]=(44,38,33)
            txt(canvas,row['id'],12,h+31,.51,(195,187,176))
            txt(canvas,'F%d'%f,11,h+63,.66,(248,248,250),2)
            txt(canvas,'%.3f s'%(f/j['fps']),12,h+94,.45,(202,195,184))
            for d in [-1,0,1]:
                for c in range(ng):
                    if not ix:
                        txt(canvas,['-1',' 0','+1'][d+1]+'  '+labels[c],x+7,27,.41,shades[c])
                    if f+d in recent:
                        tile_img=tile(recent[f+d][c],row['box'],strip,row_height-14)
                        canvas[h+5:h+row_height-9,x:x+strip]=tile_img
                    else:txt(canvas,'OUTSIDE',x+19,h+80,.48,(155,144,130))
                    if d==0:canvas[h+row_height-9:h+row_height-6,x:x+strip]=shades[c]
                    x+=strip+3
                x+=11
            filename='sheet-%04d.png'%(done//lines+1)
            row.update(sheet=filename,line=ix+1,layout=[prefix,h+5,strip,row_height-14,ng],context=[n for n in [f-1,f,f+1]if 0<=n<j['frames']])
            done+=1
            if done%lines==0 or done==len(jobs):
                file=contained(where,filename)
                ok,data=cv.imencode('.png',canvas[:h+row_height+footer])
                require(ok,'不能生成逐帧索引')
                with file.open('xb')as fp:fp.write(data.tobytes())
                manifest[filename]=sha(file)
    count=0
    for f,images in enumerate(zip_longest(*(frames(path)for path in paths))):
        require(all(x is not None and x.shape[:2]==(j['height'],j['width'])for x in images),'复核画面尺寸或时间不一致')
        recent[f]=images
        if f:draw(f-1)
        recent.pop(f-2,None);count+=1
    require(count==j['frames'],'复核缺帧')
    draw(count-1)
    require(done==len(jobs),'没有收齐所有疑点画面')
    return manifest

VERDICTS={'consistent':'动作一致','boundary':'裁切处连续','linked':'关联检查通过','corrected':'修正后通过','defect':'需要继续修正','uncertain':'证据不足'}
def decision_report(report,records):
    """A decision can explain an unreadable point. It cannot erase numeric failure or invent a coordinate."""
    require(isinstance(records,dict)and set(records)=={'review','items'} and records['review']==fingerprint(report)
            and isinstance(records['items'],list),'判读文件与本轮复核证据不匹配')
    queue={row['id']:row for row in report['cases']};seen=set();entries=[]
    for item in records['items']:
        require(isinstance(item,dict)and set(item)=={'id','frame','verdict','finding'}and
                item['id']in queue and item['id']not in seen,'判读缺少字段、编号重复或不属于本轮')
        seen.add(item['id'])
        job=queue[item['id']];result=item['verdict']
        require(type(item['frame'])is int and item['frame']==job['frame']and result in VERDICTS
                and isinstance(item['finding'],str)and 6<=len(item['finding'].strip())<=800,'缺少逐帧观察或帧号错误')
        current=job.get('after',job.get('before',{}))
        if current and current['px']is not None and current['px']>job['tolerance_px']:
            require(result=='defect','实测超出容差，不能签为通过')
        if result=='linked':
            numeric=job.get('after',{}).get('px')
            signal=job.get('after_visible')
            require(report.get('trial',{}).get('accepted')and any(c['frame']==job['frame'] for c in report['changes']) and (
                    (numeric is not None and numeric<=job['tolerance_px']) or
                    (type(signal)is bool and signal==job.get('reference_visible'))),'关联检查必须在改动的同帧得到独立测量佐证')
        if result=='corrected':
            require(report.get('trial',{}).get('accepted') and any(c['frame']==job['frame'] and c['probe']==job['name']for c in report['changes']),
                    '修正必须有同帧、同对象且经过 AE 复测的记录')
        entries.append(dict(**item,name=job['name'],sheet=job['sheet'],line=job['line']))
    require(seen==set(queue),'没有逐项判读，缺少 '+str(sorted(set(queue)-seen)[:12]))
    require(entries,'没有待判读画面。需要检查特定动作时，通过区间或测量指定真实帧')
    require(len(entries)<3 or len({''.join(r['finding'].split())for r in entries})>1,'不能用同一句话批量替代逐项判读')
    pending=[r['id']for r in entries if r['verdict']=='uncertain']
    defects=[r['id']for r in entries if r['verdict']=='defect']
    state='needs_fix' if defects or report['blocking']else ('inconclusive'if pending or report.get('unlocated')else 'reviewed')
    return {'review':records['review'],'state':state,'total':len(entries),'frames':len({r['frame']for r in entries}),
            'counts':{v:sum(r['verdict']==v for r in entries) for v in VERDICTS},'defects':defects,'unresolved':pending,
            'unlocated':report.get('unlocated',[]),'blocking':report['blocking'],'items':entries,
            'scope':'仅适用于列出的疑点和本次渲染，保留原始未测记录。此记录不代表用户认可。'}

def conclude(root,j,folder,decisions):
    from lifecycle import verified
    folder=absolute(folder)
    require(folder.is_dir()and folder.resolve()==folder and not link(folder),'复核目录发生变化')
    if folder.is_relative_to(root):
        require(folder.parent==contained(root,'checks'),'不能在项目内的非复核目录写判读')
    report=read(contained(folder,'review.json'))
    require(report['project']==j['id']and report['reference_sha256']==j['reference_sha256'],'证据来自其他项目')
    require(sha(j['reference'])==j['reference_sha256'],'参考视频发生变化')
    if report.get('version'):
        require(verified(root,j,report['version'])['key']==report['seal'],'原交付版已变动')
    else:
        require(sha(report['plan'])==report['plan_sha256'],'原时间轴已有变化，请重新测量')
        media=absolute(report['media'])
        require(fingerprint(report['input_files'])==report['inputs'],'复核素材清单不符')
        for rel,digest in report['input_files'].items():
            require(sha(contained(media,rel))==digest,'原素材已有变化 '+rel)
    require(not contained(folder,'复核结论.html').exists()and not contained(folder,'decisions.json').exists(),'本次判读已有结论，请另开复核')
    for row in report['cases']:
        if 'detail'in row:
            require(row['detail']=='frame-%06d.png'%row['frame'] and row['detail']in report['manifest'],'原尺寸取证缺失')
        require(re.fullmatch(r'sheet-[0-9]{4,}\.png',row['sheet']) and row['sheet']in report['manifest'],'缺少核对图页')
    for name,expected in report['manifest'].items():
        require(sha(contained(folder,name))==expected,'判读画面或时间轴已变更 '+name)
    tracking=report.get('temporary')is True
    if tracking:
        from lifecycle import registry,unchanged,own,review_guard
        require(folder.parent==contained(root,'checks'),'临时复核目录必须属于本项目')
        prior=registry(root)['units'].get(folder.relative_to(root).as_posix())
        require(prior and prior['kind']=='review','未登记的取证目录')
        unchanged(folder,prior);review_guard(root,folder,prior['files'])
    result=decision_report(report,read(decisions))
    out=dump(contained(folder,'decisions.json'),result,new=True)
    page=write_page(folder,report,result)
    if tracking:own(root,folder,'review')
    return {**{k:v for k,v in result.items()if k!='items'},'file':str(out),'page':str(page)}

def write_page(folder,report,decisions=None):
    from core import HOME
    table={r['id']:r for r in decisions['items']}if decisions else {}
    items=[]
    matched={(r['name'],r['frame']):r for r in report.get('trial',{}).get('repaired',[])}
    for job in report['cases']:
        code=job['id']
        note=table.get(code,{})
        ob=job.get('before',{});now=job.get('after',{})
        frame=job['frame']
        pair=matched.get((job['name'],frame),{})
        items.append(dict(id=code,frame=frame,name=job['name'],sheet=job['sheet'],detail=job.get('detail'),layout=job['layout'],
            pixels=[job.get(key)for key in ('reference_pixels','before_pixels','after_pixels')] if 'reference_pixels'in job else None,
            minimum=job.get('min_pixels'),visibility=[job.get(key)for key in ('reference_visible','before_visible','after_visible')] if 'reference_visible'in job else None,
            reason=job['reasons'],before=pair.get('before',ob.get('px')),after=pair.get('after',now.get('px')),limit=job.get('tolerance_px'),
            rechecked=ob.get('primary',{}).get('reason')=='missed',
            extra_check=ob.get('primary',{}).get('reason')in ('sparse','disagree'),verdict=VERDICTS.get(note.get('verdict'),'尚未判读'),finding=note.get('finding',''),
            edits=[v['layer']for v in report['changes']if v['frame']==frame]))
    payload=dict(items=items,rate=report['rate'],stage=decisions['state']if decisions else 'queue',
        version=report['version']or '工作稿',release=report['plugin'],blocking=len(report['blocking']),
        notes=report.get('unlocated',[]),has_video='左右对照.mp4'in report['manifest'],
        trial=report.get('trial',{}).get('accepted'),count=len(set(r['frame']for r in items)))
    encoded=json.dumps(payload,ensure_ascii=True,allow_nan=False).replace('<',r'\u003c').replace('>',r'\u003e')
    tpl=(HOME/'templates/casebook.html').read_text('utf-8-sig')
    return write(contained(folder,'复核结论.html'if decisions else '逐帧取证.html'),
                 tpl.replace('/*REVIEW*/',encoded),new=True)

def guidance(screen,picture=(),comparison=None,sound=None):
    """Prompt the local skill to own technical follow-up, including successful rescans."""
    wanted=[];ids=set()
    for r in screen:
        retry=r.get('retry_frames',[])
        if r['state']=='pass'and not retry and not r.get('recovered') and not r.get('crosschecks'):continue
        ids.update(retry);ids.update(r.get('unmeasured',[]))
        for row in r.get('measurements',[]):
            if row['px']is not None and row['px']>r['tolerance_px']:ids.add(row['frame'])
        wanted.append(r['name'])
    for r in picture:
        if r['state']!='pass':
            wanted.append(r['rule']);ids.update(r.get('frames',[]))
    for k in ('inspect_dark','inspect_bright','repeated_frames'):
        if (comparison or {}).get(k):
            wanted.append(k);ids.update(comparison[k])
    if (sound or {}).get('state')in ('manual','fail'):wanted.append('R12')
    return dict(reviewer='Codex',required=bool(wanted),known_frames=len(ids),objects=wanted,
        action='recheck'if wanted else 'normal_playback',request_user_review=False)

