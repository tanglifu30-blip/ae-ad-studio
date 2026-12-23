"""Reference timing, motion cues and asset catalog. No footage is used as a visual layer."""
from core import *
from collections import defaultdict
from PIL import Image
import cv2 as cv, numpy as np, zipfile, io, html

def timing(src):
    meta=probe(src)
    v=video(meta)
    times=run(['ffprobe','-v','error','-select_streams','v:0','-show_frames','-show_entries','frame=best_effort_timestamp_time','-of','csv=p=0',src])
    pts=[float(t.split(',')[0])for t in times.splitlines() if re.match(r'^-?[0-9]+(?:\.[0-9]+)?(?:,|$)',t)]
    require(len(pts)>1,'参考片没有足够的可分析视频帧')
    dif=np.diff(pts)
    require(np.min(dif)>0,'原视频的时间戳未递增')
    fps_str=v['avg_frame_rate']if v['avg_frame_rate']not in ('0/0','0') else v['r_frame_rate']
    measured=float(1/np.median(dif))
    variable=bool(np.max(np.abs(dif-np.median(dif)))>max(.0016,.05/float(measured)))
    if variable:
        rate_choices=['24000/1001','24','25','30000/1001','30','50','60000/1001','60']
        fps_str=min(rate_choices,key=lambda k:abs(rate(k)-measured))
    fps=rate(fps_str)
    drift=max(abs((t-pts[0])*fps-i)for i,t in enumerate(pts))
    variable=variable or drift>.35
    rot=int(next((x['rotation'] for x in v.get('side_data_list',[])if x.get('rotation')is not None),v.get('tags',{}).get('rotate',0)))%360
    require(rot in (0,90,180,270),'需要先确认非直角旋转的画布')
    width,height=int(v['width']),int(v['height'])
    if rot in (90,270):width,height=height,width
    require(min(width,height)>=32 and max(width,height)<=30000,'画布尺寸异常')
    length=float(v.get('duration',0)or (pts[-1]-pts[0]+np.median(dif)))
    n=round(length*fps) if variable else len(pts)
    a=audio(meta)
    offset=float(a.get('start_time',pts[0]))-pts[0] if a else 0
    return dict(width=width,height=height,frames=n,rate=fps_str,fps=fps,duration=n/fps,variable=variable,rotation=rot,
        source_frames=len(pts),source_seconds=length,source_audio=a.get('codec_name')if a else None,audio_offset=offset,source_start=pts[0],
        sample_aspect=v.get('sample_aspect_ratio','1:1')),pts

def scan_catalog(src):
    src=absolute(src)
    require(src.exists()and not link(src),'找不到素材路径 '+str(src))
    if src.is_dir():
        rows=[(x.relative_to(src).as_posix(),x.stat().st_size)for x in check_tree(src)]
    elif src.suffix.lower()=='.zip':
        with zipfile.ZipFile(src)as z:
            rows=[]
            for item in z.infolist():
                if item.is_dir():continue
                require(not item.flag_bits&1 and item.external_attr>>28!=10,'加密或软链接条目不支持')
                rows.append((item.filename,item.file_size))
    else:rows=[(src.name,src.stat().st_size)]
    seen=set();groups=defaultdict(list);still=[]
    for rel,sz in sorted(rows):
        safe_parts(rel)
        require(rel.casefold()not in seen,'重复或大小写冲突的素材名 '+rel);seen.add(rel.casefold())
        if Path(rel).suffix.lower() not in ['.png','.jpg','.jpeg','.wav']:continue
        require(0<sz<512*1024**2,'单个素材过大或为空')
        m=re.fullmatch(r'(.*?)([0-9]+)(\.[Pp][Nn][Gg])',rel)
        if m:groups[(m[1],m[3])].append((int(m[2]),rel,sz))
        else:still.append((rel,sz))
    entries=[]
    for (base,ext),seq in groups.items():
        digits=max(len(x[1])-len(base)-len(ext)for x in seq)
        require(len({x[0]for x in seq})==len(seq),'目录存在重复的序列编号 '+base)
        if len(seq)<2:
            still.append((seq[0][1],seq[0][2]));continue
        seq.sort()
        missing=seq[-1][0]-seq[0][0]+1-len(seq)
        entries.append(dict(kind='sequence',label=base+('#'*digits)+ext,n=len(seq),gaps=missing,first=seq[0][0],
                members=[x[1] for x in seq],bytes=sum(x[2] for x in seq)))
    for rel,sz in sorted(still):entries.append(dict(kind='audio'if rel.lower().endswith('.wav')else 'still',label=rel,n=1,gaps=0,members=[rel],bytes=sz))
    require(entries,'没有可识别的 PNG、JPEG 或 WAV 素材')
    for i,e in enumerate(entries):e['index']=i
    return {'source':str(src),'zip_sha256':sha(src)if src.is_file()and src.suffix.lower()=='.zip'else None,'items':entries}

def catalog(root,role,src):
    root,j=project(root);name(role)
    db=scan_catalog(src)
    target=contained(root,'analysis/assets-'+role+'.json')
    if target.exists():require(read(target)==db,'此代号已使用，请给改版素材新代号')
    else:dump(target,db,new=True)
    return {'role':role,'index':str(target),'sequences':sum(a['kind']=='sequence'for a in db['items']),'stills_and_audio':sum(a['kind']!='sequence'for a in db['items'])}

def asset_preview(root,role,indexes,label,temporary=False):
    """Read native first/middle/last stills for disambiguation. Never re-encode or modify artwork."""
    root,j=project(root);name(role);name(label)
    db=read(contained(root,'analysis/assets-'+role+'.json'));src=Path(db['source'])
    require(src.is_absolute()and src.exists()and not link(src),'素材来源发生变化')
    require(1<=len(indexes)<=12 and len(set(indexes))==len(indexes)and all(0<=i<len(db['items'])for i in indexes),'每批 1 至 12 个不同的有效素材编号')
    if db['zip_sha256']:require(sha(src)==db['zip_sha256'],'素材压缩包已改变')
    from lifecycle import sample_folder,own
    base=sample_folder(root,'asset',label,temporary)
    result=[]
    z=zipfile.ZipFile(src)if db['zip_sha256']else None
    total=0
    try:
        for i in indexes:
            item=db['items'][i];members=item['members']
            require(item['kind']in ('still','sequence'),'需要 PNG 或 JPEG 图像')
            for n in sorted({0,len(members)//2,len(members)-1}):
                rel=members[n];safe_parts(rel)
                ext=Path(rel).suffix.lower()
                require(ext in ('.png','.jpg','.jpeg'),'未知预览类型')
                file=contained(base,f'{i:03d}-{n:05d}'+ext)
                if z:
                    info=z.getinfo(rel)
                    total+=info.file_size
                    require(total<200*1024**2 and info.external_attr>>28!=10,'请减少一次取样数或检查素材')
                    with z.open(info)as fi,file.open('xb')as fo:shutil.copyfileobj(fi,fo)
                else:
                    require(src.is_dir()or src.name==rel,'素材来源不匹配')
                    original=contained(src,rel)if src.is_dir()else src
                    total+=original.stat().st_size;require(total<200*1024**2,'取样体积过大')
                    copynew(original,file)
                with Image.open(file)as im:
                    im.verify()
                    result.append(dict(index=i,member=n,original=rel,file=str(file),size=list(im.size),mode=im.mode))
    finally:
        if z:z.close()
    dump(base/'index.json',result,new=True)
    if temporary:own(root,base,'sample')
    return result

def stage(root,role,index,asset,loops=1,member=None,sequence_use=None,drawn_facing=None):
    root,j=project(root);name(role);name(asset)
    require(1<=loops<=9999,'循环次数不合理')
    db=read(contained(root,'analysis/assets-'+role+'.json'));src=Path(db['source'])
    require(src.is_absolute()and not link(src)and src.exists(),'素材来源发生改变')
    require(0<=index<len(db['items']),'素材编号无效')
    item=db['items'][index]
    if member is not None:
        require(item['kind']=='sequence'and 0<=member<len(item['members'])and loops==1,'独立静帧需指定正确的序列、帧序号和单次循环')
        item={**item,'kind':'still','gaps':0,'members':[item['members'][member]],'bytes':0}
    require(not item['gaps'],'序列缺帧，须先补齐或确认改为逐帧素材')
    require(item['bytes']<=4*1024**3,'单项素材总量过大')
    seq=item['kind']=='sequence'
    if db['zip_sha256']:require(sha(src)==db['zip_sha256'],'素材压缩包已改变')
    files=[]
    with scratch(root,'ingest')as tmp:
        z=zipfile.ZipFile(src)if db['zip_sha256']else None
        try:
            shape=None;mode=None
            for n,rel in enumerate(item['members']):
                safe_parts(rel)
                out=tmp/((f'frame_{n:05}' if seq else 'original')+Path(rel).suffix.lower())
                if z:
                    info=z.getinfo(rel)
                    require(info.file_size<512*1024**2 and info.external_attr>>28!=10,'异常压缩文件')
                    with z.open(info)as r,out.open('xb')as f:shutil.copyfileobj(r,f)
                else:
                    require(src.is_dir() or rel==src.name,'来源不匹配')
                    copynew(contained(src,rel)if src.is_dir()else src,out)
                if item['kind']!='audio':
                    with Image.open(out)as im:
                        require(im.format in ['PNG','JPEG']and (not seq or im.format=='PNG') and max(im.size)<=30000,'图像格式不匹配')
                        shape=shape or im.size
                        require(im.size==shape,'序列中有尺寸跳变 '+rel)
                        mode=im.mode;im.verify()
                files.append(out)
        finally:
            if z:z.close()
        require(files,'无可导入文件')
        spec={'id':asset,'path':asset+'/'+files[0].name,'folder':'g','n':len(files)if seq else 0,'loop':loops}
        if shape:spec['size']=list(shape)
        record={'asset':spec,'catalog':role,'index':index,'names':item['members'],'sha256':[sha(f)for f in files],'mode':mode}
        meta=contained(root,'specs/source-'+asset+'.json')
        require(sequence_use is None or seq and sequence_use in ('original','action','exit','custom'),'请为完整 PNG 序列指定用途')
        require(drawn_facing is None or seq and drawn_facing in ('left','right'),'仅完整序列可登记原画方向')
        if seq:
            if meta.exists() and sequence_use is None:
                old=read(meta)
                if 'sequence_use'in old:record['sequence_use']=old['sequence_use']
            else:record['sequence_use']=sequence_use or 'original'
            if drawn_facing is not None:record['drawn_facing']=drawn_facing
            elif meta.exists()and 'drawn_facing'in read(meta):record['drawn_facing']=read(meta)['drawn_facing']
            use=record.get('sequence_use')
            require(use!='exit'or 'drawn_facing'in record,'退场动作须确认原画方向，并在方案内绑定行进层')
            require('drawn_facing'not in record or use in ('original','action','exit'),'登记方向时必须开启原帧保护')
        if meta.exists():require(read(meta)==record,'该素材编号已用于另一版本，需换名')
        for f in files:copynew(f,contained(root,'media/'+asset+'/'+f.name))
        if not meta.exists():dump(meta,record,new=True)
    return spec

def frames(src):
    cap=cv.VideoCapture(str(src));require(cap.isOpened(),'无法解码 '+str(src))
    try:
        while True:
            ok,im=cap.read()
            if not ok:break
            yield im
    finally:cap.release()

def estimate(a,b):
    pts=cv.goodFeaturesToTrack(a,90,.025,9)
    if pts is None or len(pts)<8:return None
    end,status,err=cv.calcOpticalFlowPyrLK(a,b,pts,None,winSize=(17,17),maxLevel=3)
    if end is None:return None
    mask=(status.flatten()>0)&(err.flatten()<24)
    if mask.sum()<7:return None
    x=pts[mask].reshape(-1,2);y=end[mask].reshape(-1,2)
    M,inliers=cv.estimateAffinePartial2D(x,y,method=cv.RANSAC,ransacReprojThreshold=2.0)
    if M is None or inliers is None:return None
    frac=inliers.sum()/len(pts)
    if frac<.30:return None
    ctr=np.array([a.shape[1]/2,a.shape[0]/2])
    delta=M[:,:2]@ctr+M[:,2]-ctr
    return [round(float(v),5)for v in (delta[0],delta[1],np.hypot(*M[:,0]),np.degrees(np.arctan2(M[1,0],M[0,0])),frac)]

def transitions(rows,fps):
    # Strong histogram shifts and the leading edge of sustained UI/zoom changes.
    cuts={0};flashes=[];span=max(2,round(fps*.09)); quiet=max(3,round(fps*.16))
    for i,d,lum,h,f in rows[1:]:
        if lum>222 and rows[i-1][2]<=222:flashes.append(i)
        before=rows[max(0,i-quiet):i];after=rows[i:i+span]
        jump=d>10 and d>2.05*max(1,np.median([r[1]for r in before])) and np.median([r[1]for r in after])>10
        enter=d>=10 and h>.20 and np.mean([r[3] for r in after])>.16
        sharp=h>.33 and d>20 or d>43 and h>.29 or d>65
        if sharp and h>=max(r[3]for r in rows[max(0,i-2):i+3]):cuts.add(i)
        elif (enter or jump) and i-max(cuts)>max(3,round(.25*fps)):cuts.add(i)
    # Compact ramps, retaining both edges of longer fades.
    keep=[0]
    for i in sorted(cuts-{0}):
        if i-keep[-1]>=max(3,round(fps*.15)):keep.append(i)
        elif rows[i][1]>40 and rows[i][3]>.29 and rows[keep[-1]][1]>35 and rows[i][3]>rows[keep[-1]][3]:keep[-1]=i
    return keep,flashes

def scan(src,meta):
    rows=[];prev=None;sc=min(1,300/max(meta['width'],meta['height']))
    for i,im in enumerate(frames(src)):
        require(im.shape[:2]==(meta['height'],meta['width']),'视频方向与有效分辨率不一致')
        small=cv.resize(im,None,fx=sc,fy=sc,interpolation=cv.INTER_AREA)
        grey=cv.cvtColor(small,cv.COLOR_BGR2GRAY)
        difference=round(float(cv.absdiff(small,prev[0]).mean()),3)if prev is not None else 0.0
        light=round(float(grey.mean()),3)
        flow=estimate(prev[1],grey)if prev is not None and 1<difference<40 else None
        if flow:flow[0]=round(flow[0]/sc,3);flow[1]=round(flow[1]/sc,3)
        h=cv.calcHist([small],[0,1,2],None,[8,8,8],[0,256]*3);cv.normalize(h,h,1,0,cv.NORM_L1)
        hist=round(float(cv.compareHist(prev[2],h,cv.HISTCMP_BHATTACHARYYA)),4)if prev else 0
        rows.append([i,difference,light,hist,flow]);prev=(small,grey,h)
    require(len(rows)==meta['frames'],f"时间戳与解码帧数不一致 {len(rows)} / {meta['frames']}")
    cuts,flashes=transitions(rows,meta['fps'])
    return rows,cuts,flashes

def storyboard(root,src,j,cuts,flashes,extra=(),label='board'):
    name(label);a=root/'analysis'
    length=j['frames'];fps=j['fps']
    picks=sorted({0,length-1,*cuts,*flashes,*extra,*range(0,length,max(1,round(fps*1.25)))})
    require(picks[0]>=0 and picks[-1]<length,'抽帧超出范围')
    folder=contained(root,'analysis/'+label);folder.mkdir(exist_ok=False)
    cards=[]
    for i in range(0,len(picks),36):
        group=picks[i:i+36]
        sel='+'.join(f'eq(n,{k})'for k in group)
        vf="select='"+sel+"',scale=312:420:force_original_aspect_ratio=decrease:flags=lanczos"
        ff('-i',src,'-vf',vf,'-fps_mode','passthrough','-q:v','3','-start_number','0','-frames:v',len(group),folder/(str(i)+'-%03d.jpg'))
        for k,f in enumerate(group):
            fn=f'{i}-{k:03}.jpg'
            require((folder/fn).exists(),'抽帧失败')
            note='切点候选' if f in cuts else '白闪候选'if f in flashes else ''
            cards.append(f'<figure><img loading="lazy" alt="第 {f} 帧" src="{fn}"><figcaption>F{f:04} · {f/fps:.2f}s　{note}</figcaption></figure>')
    write(folder/'index.html',f'''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>分镜取样</title>
<style>body{{background:#101218;color:#f7f6fc;font:15px "Microsoft YaHei",sans-serif;margin:4vw}}main{{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,214px),1fr));gap:24px 12px}}figure{{margin:0}}img{{width:100%;display:block}}figcaption{{font-size:13px;color:#f9c270;line-height:2}}h1{{font-size:24px}}</style>
<h1>{html.escape(j['title'])} · 分镜取样</h1><p>{j['width']} × {j['height']}　{j['rate']} fps　{length} 帧　{j['duration']:.3f} 秒</p><main>{''.join(cards)}</main></html>''',new=True)
    # Tile small contact sheets for Codex inspection, preserving shot numbering in a separate index.
    for i in range(0,len(picks),12):
        g=picks[i:i+12];sel='+'.join(f'eq(n,{k})' for k in g)
        vf="select='"+sel+"',scale=274:330:force_original_aspect_ratio=decrease:flags=area,tile=4x"+str(math.ceil(len(g)/4))+":padding=4:color=0x16161a"
        ff('-i',src,'-vf',vf,'-frames:v','1','-q:v','3',folder/f'sheet-{i//12:02}.jpg')
    dump(folder/'frames.json',{'order':'从左到右，从上到下','frames':picks,'sheets':[picks[i:i+12]for i in range(0,len(picks),12)]})
    return str(folder/'index.html')

def reference(root,j):
    if not j['normalized']:return Path(j['reference'])
    file=contained(root,'analysis/reference-cfr.mp4')
    if j.get('normalized_sha256'):require(sha(file)==j['normalized_sha256'],'对齐参考片已变化')
    return file

def analyze(dest,src,title,archives=(),limit=None):
    root=absolute(dest);src=absolute(src)
    require(not root.exists()and not link(root)and root==root.resolve(),'输出必须是尚未存在的独立项目目录')
    require(src.is_file()and not link(src),'找不到参考视频')
    md,pts=timing(src)
    root.mkdir(parents=True)
    for sub in ['analysis','specs','media','versions','checks','.work']:(root/sub).mkdir()
    j={'format':FORMAT,'id':uuid.uuid4().hex,'title':title or src.stem,'reference':str(src),'reference_sha256':sha(src),
       **md,'normalized':bool(md['variable']or md['rotation']or abs(md['source_start'])>.002 or md['sample_aspect'] not in('1:1','N/A'))}
    dump(root/'project.json',j,new=True)
    v=reference(root,j)
    if j['normalized']:
        ff('-i',src,'-map','0:v:0','-an','-vf',f"setpts=PTS-STARTPTS,fps={j['rate']},setsar=1,tpad=stop=1:stop_mode=clone",
           '-frames:v',j['frames'],'-c:v','libx264','-crf','12','-preset','fast','-pix_fmt','yuv444p',v)
    a=root/'analysis'
    if md['source_audio']:
        offset=md['audio_offset']
        shift=(f'adelay={round(offset*1000)}:all=1,'if offset>.0005 else f'atrim=start={-offset:.7f},asetpts=PTS-STARTPTS,'if offset<-.0005 else '')
        ff('-i',src,'-vn','-map','0:a:0','-af',shift+'aresample=48000,apad,atrim=end_sample='+str(round(j['duration']*48000)),'-ac',2,'-c:a','pcm_s16le',root/'media/mix.wav')
    if j['normalized']:j['normalized_sha256']=sha(v)
    if md['source_audio']:j['mix_sha256']=sha(root/'media/mix.wav')
    atomic(root/'project.json',j)
    rows,cuts,flashes=scan(v,j)
    dump(a/'motion.json',{'columns':['帧','帧间平均差','亮度','颜色分布变化','相邻帧全局运动估计 dx dy 缩放 角度 支持率'],'rows':rows})
    mapping=np.searchsorted(np.array(pts)-pts[0],np.arange(j['frames'])/j['fps']+1e-6,side='right').clip(1,len(pts))-1
    dump(a/'timing.json',{'source_pts':pts,'normalized_to_source':mapping.tolist() if j['variable'] else list(range(len(pts)))})
    shots=[dict(start=f,end=b,action='待看图确认',actors=[],events=[],camera=None)for f,b in zip(cuts,cuts[1:]+[j['frames']])]
    dump(a/'shots.json',dict(shots=shots,flashes=flashes))
    board=storyboard(root,v,j,cuts,flashes)
    reports=[];summary=[]
    for binding in archives:
        role,sep,path=binding.partition('=')
        require(sep and role and path,'素材参数格式为 role=文件路径')
        info=catalog(root,role,path);reports.append(info)
        items=read(info['index'])['items']
        summary.append(f"- {role}　{Path(path).name}，{info['sequences']} 组序列，{info['stills_and_audio']} 个单项。")
        for e in items:
            if e['kind']=='sequence':summary.append(f"  - 编号 {e['index']}　{e['label']}　{e['n']} 帧　断号 {e['gaps']}")
    write(a/'素材需求.md',f"""# {j['title']} · 制作准备
{j['width']} × {j['height']}　{j['rate']} fps　{j['frames']} 帧　{j['duration']:.3f} 秒

[打开镜头取样](board/index.html)　[切点候选和待确认事件](shots.json)

## 已读取的素材
{chr(10).join(summary)or '仅有成片，先依据分镜确认出现的对象。'}

## 分镜复核时逐项填写
- 主角与敌人　标明每个身份、动作、朝向、是否必须使用原序列，原件建议放在 输入/角色 和 输入/敌人。
- 美术　场景、界面、技能图标、立绘、道具、片尾资产放在 输入/美术。缺图经授权仅用 Codex 内置生图。
- 指定的 Logo、商店按钮、品牌字体、文案放在 输入/品牌。无法辨认的内容需核实。
- 原声　{'已对齐到 48 kHz 双声道，音轨为混合音频' if md['source_audio']else '参考片不含音频'}。
- 未知项标注对应帧段、影响、是否需用户提供、可代做方式。候选切点与镜头运动估计需要结合实际画面判断。

## 为本片建立的验收表

| 主合成帧段 | 前置状态和动作 | 接触与结果 | 画面信号、阈值及位置 | 合成内的时间范围 | Codex 逐帧判读 |
| --- | --- | --- | --- | --- | --- |
| 待量取 | 分开记录输入和目标 | 标出入点、停留、退出 | 先量参考，再检查成片 | 按镜头起点换算 | 遮挡和用户更正 |

限定来源时为每组素材保留原件名、角色、动作、成员数与原稿记录。动作试做和正式版本分开。记录手工补键、画外未测帧及美术差异，不计算整片还原百分比。
""")
    return {'project':str(root),'board':board,'shots':cuts,'flashes':flashes,'materials':str(a/'素材需求.md'),'archives':reports,'reference':md}
