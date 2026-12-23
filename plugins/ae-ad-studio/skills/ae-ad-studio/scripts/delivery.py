"""Render integrity, left/right video assembly and relocated package check."""
from ae_host import *
from rules import evaluate,scope_diff
from vision import pixel_check
from analysis import frames, reference
from itertools import zip_longest
import cv2 as cv,numpy as np,zipfile,html

def stream(p,mapping):
    return ff('-i',p,'-map',mapping,'-c','copy','-f','hash','-hash','sha256','-').strip()
def compose_audio(j,root,visual,out):
    if not j['source_audio']:
        ff('-i',visual,'-map','0:v:0','-c:v','copy','-an','-map_metadata','-1','-movflags','+faststart',out)
        return 'silent'
    if j.get('mix_sha256'):require(j['mix_sha256']==sha(contained(root,'media/mix.wav')),'对齐音轨有变化')
    metadata=audio(probe(j['reference']))
    exact=(j['source_audio']=='aac'and not j['normalized']and abs(j['audio_offset'])<.001 and
            abs(float(metadata.get('duration',j['duration']))-j['duration'])<max(1/j['fps'],.025))
    au=j['reference']if exact else root/'media/mix.wav'
    ff('-i',visual,'-i',au,'-map','0:v:0','-map','1:a:0','-c:v','copy',*(['-c:a','copy']if exact else ['-c:a','aac','-b:a','256k']),
       '-map_metadata','-1','-movflags','+faststart',out)
    require(stream(visual,'0:v:0')==stream(out,'0:v:0'),'封装后 AE 画面流变化')
    if exact:require(stream(out,'0:a:0')==stream(j['reference'],'0:a:0'),'原声音频包不一致')
    return 'original-aac'if exact else 'aligned-pcm-to-aac'
def combine(j,left,right,out,first=None,end=None):
    a=0 if first is None else first;b=j['frames']if end is None else end
    require(0<=a<b<=j['frames'],'时间选择越界')
    partial=first is not None or end is not None
    rate_q=Fraction(j['rate'])
    require(rate_q>0 and abs(float(rate_q)-j['fps'])<1e-6,'项目帧率不一致')
    # hstack framesync compares PTS, so both streams must first use one tick per frame.
    clock=f"settb=expr={rate_q.denominator}/{rate_q.numerator},setpts=N"
    pair=''
    for idx,key in enumerate(('l','r')):
        pair+=f"[{idx}:v:0]trim=start_frame={a}:end_frame={b},{clock},setsar=1[{key}];"
    pair+='[l][r]hstack=inputs=2:shortest=1[p]'
    amap=['-an']
    if j['source_audio']:
        if partial:
            hz=int(audio(probe(right))['sample_rate'])
            start_sample,end_sample=[round(i*hz/rate_q) for i in (a,b)]
            pair+=f";[1:a:0]atrim=start_sample={start_sample}:end_sample={end_sample},asetpts=PTS-STARTPTS[s]"
            amap=['-map','[s]','-c:a','aac','-b:a','192k']
        else:amap=['-map','1:a:0','-c:a','copy']
    ff('-i',left,'-i',right,'-filter_complex',pair,'-map','[p]',*amap,'-fps_mode','passthrough','-enc_time_base:v',f'{rate_q.denominator}/{rate_q.numerator}','-c:v','libx264','-crf','14','-preset','fast',
       '-pix_fmt','yuv420p' if j['height']%2==0 else 'yuv444p','-map_metadata','-1','-movflags','+faststart',out,timeout=5400)
    if not partial and j['source_audio']:require(stream(right,'0:a:0')==stream(out,'0:a:0'),'对照音轨不一致')
    check_stream(out,j,2,b-a)
    result={'rate':str(rate_q),'tick':str(1/rate_q),'first':a,'end_exclusive':b,'frames':b-a}
    if partial and j['source_audio']:
        from sound import excerpt_check
        result['sound']=excerpt_check(j,right,out,a,b)
        require(result['sound']['state']!='fail','修订短片原声采样不一致 '+str(result['sound']['samples'][:3]))
    return result
def check_stream(p,j,mult=1,n=None):
    q=probe(p,count=True);v=video(q)
    require((int(v['nb_read_frames']),v['width'],v['height'])==(n or j['frames'],j['width']*mult,j['height']),'成片帧数或分辨率不符')
    require(abs(rate(v['avg_frame_rate'])-j['fps'])<.002 and abs(float(v.get('start_time',0)))<.002,'帧率或起点漂移')
    au=[s for s in q['streams'] if s['codec_type']=='audio']
    require(len(au)==int(bool(j['source_audio'])),'丢声音或叠音')
    if au:
        require(abs(float(au[0].get('start_time',0)))<.025 and abs(float(au[0].get('duration',0))-(n or j['frames'])/j['fps'])<max(1/j['fps'],.05),'音频头尾不匹配')
def compare(j,left,right,side,allowed=(),protected=False,windows=()):
    w=j['width'];deltas=[];unexpected=[];outside=[];still=[];dark=[];light=[];previous=None;error=[];sameframe=[];sample=[]
    for i,(a,b,c) in enumerate(zip_longest(frames(left),frames(right),frames(side))):
        require(a is not None and b is not None and c is not None,'无法逐帧配对')
        delta=[float(cv.absdiff(a,c[:,:w]).mean()),float(cv.absdiff(b,c[:,w:]).mean())]
        require(max(delta)<8.5,f'第 {i} 帧左右顺序或时间不同步')
        deltas.append(delta)
        if any(t[0]<=i<t[1] for t in allowed):pass
        elif protected:
            mae=float(cv.absdiff(a,b).mean());outside.append(mae)
            if mae>5:unexpected.append([i,round(mae,3)])
        if not protected:
            gray=cv.cvtColor(b,cv.COLOR_BGR2GRAY)
            if gray.mean()<4 and a.mean()>20:dark.append(i)
            if gray.mean()>251 and a.mean()<210:light.append(i)
            if previous is not None and cv.absdiff(gray,previous).mean()<.02:still.append(i)
            previous=gray
            small_a=cv.resize(a,(64,64),interpolation=cv.INTER_AREA)
            small_b=cv.resize(b,(64,64),interpolation=cv.INTER_AREA)
            error.append([i,round(float(cv.absdiff(small_a,small_b).mean()),2)])
            for q in windows:
                if q['start']<=i<q['end']:
                    from vision import region_diff
                    v=region_diff(a,b,q['rect'])
                    if v>q['max_mae']:sameframe.append([q.get('name','ROI'),i,round(v,3)])
    require(len(deltas)==j['frames'],'解码帧数不符')
    if protected:
        require(outside and not unexpected and np.mean(outside)<2.5,'保护区出现意外改动 '+str(unexpected[:6]))
    require(not sameframe,'指定对齐区域偏差 '+str(sameframe[:4]))
    return {'frames':len(deltas),'left_right_mae':np.mean(deltas,axis=0).round(4).tolist(),'max_reencode':round(float(np.max(deltas)),3),
       'protected_frames':len(outside),'protected_mean_difference':float(np.mean(outside)) if outside else None,
       'inspect_dark':dark,'inspect_bright':light,'repeated_frames':still,
       'largest_thumbnail_differences_for_review':sorted(error,key=lambda x:-x[1])[:16]}

def package(root,j,doc,folder,temp,output):
    members=list(check_tree(folder/'AE'))
    payload={p.relative_to(folder).as_posix():sha(p)for p in members}
    expected={'AE/打开工程.md','AE/Master.aep'}|{'AE/Media/'+k for a in doc['assets']for k in media_paths(a)}
    require(set(payload)==expected,'包内有遗漏或额外文件')
    with zipfile.ZipFile(output,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=4)as z:
        for p in members:z.write(p,p.relative_to(folder).as_posix())
    with zipfile.ZipFile(output)as z:
        require(set(z.namelist())==set(payload)and len(z.namelist())==len(payload)and z.testzip()is None,'工程包不完整')
        for key,h in payload.items():
            dst=contained(temp,key)
            dst.parent.mkdir(parents=True,exist_ok=True)
            with z.open(key)as a,dst.open('xb')as b:shutil.copyfileobj(a,b)
            require(sha(dst)==h,'解压验证失败 '+key)
    report=native(root,temp/'AE',doc,j,True)
    return {'entries':len(members),'verified_in_independent_folder':True,'test':report,'sha256':sha(output)}

def review_cues(j,doc,qa):
    """Group consecutive observations. These cues must never change the authored shot loop points."""
    from probes import runs
    groups=[]
    def add(label,ids):
        for a,b in runs(sorted(set(n for n in ids if type(n)is int and 0<=n<j['frames']))):
            groups.append([a,b,label])
    if not qa:return groups
    for key,label in (('inspect_dark','异常暗场'),('inspect_bright','异常亮场'),('repeated_frames','检查停顿')):
        add(label,qa.get('compare',{}).get(key,[]))
    measured=qa.get('measured',{})
    probes={v['name']:v for v in doc.get('review',{}).get('probes',[])}
    for row in measured.get('screen',[]):
        if row.get('retry_frames'):add(row['name']+' · 二次定位',row['retry_frames'])
        if row['state']=='pass':continue
        p=probes.get(row['name'],{})
        add(row['name']+' · '+row.get('reason','复核'),row.get('unmeasured')or p.get('range',[])[:1])
    for row in measured.get('sound',{}).get('samples',[]):
        if row['state']!='pass':add('听审 · '+row.get('reason','原声'),[int(row['time_s']*j['fps'])])
    from actors import turn_queue
    turns=qa.get('structural',{}).get('actors',{}).get('facing',{})
    queue={};turn_queue(turns,queue,[])
    for label,ids in queue.items():
        for f in ids:add(label,[f])
    for row in qa.get('picture',[]):
        if row['rule']=='R14'and turns:
            add('R14 · 遮挡或匹配冲突',row.get('pixel_alerts',[]))
        elif row['state']!='pass':add(row['rule']+' · 确认画面',row['frames'])
    return sorted(groups)

def viewer(j,d,doc,previous,qa=None):
    spec={'layers':bool(qa and qa.get('layer_index')),'cues':review_cues(j,doc,qa),'title':j['title'],'fps':j['fps'],'n':j['frames'],'version':doc['ver'],
       'marks':sorted(next(c for c in doc['comps']if c['id']==doc['master'])['marks']),
       'sources':[['左参考 · 右 AE','左右对照.mp4'],['仅看成片','成片.mp4']]+([['左上版 · 右新版','修订对照.mp4']]if previous else [])}
    if not spec['marks'] or spec['marks'][0][0]!=0:spec['marks'].insert(0,[0,'开场'])
    s=(HOME/'templates/review.html').read_text('utf8')
    write(d/'逐帧审片.html',s.replace('/*CONFIG*/',json.dumps(spec,ensure_ascii=True).replace('<',r'\u003c').replace('>',r'\u003e')),new=True)

def make_report(j,d,qa):
    lines=['# '+j['title']+' · 验收记录','','工程编号 '+qa['version']+'　｜　'+str(j['frames'])+' 帧　｜　'+str(j['rate'])+' fps',
       '', '## 工程与成片','',
       '- 重新解压验证 '+str(qa['package']['entries'])+' 个文件，所有实际素材引用位于解压目录内。',
       '- AE 主合成渲染后经逐帧检查，对照左侧为参考画面，右侧为 AE。音轨模式为 '+qa['audio']+'。',
       '- 自动检查覆盖所声明的事件与区域。未声明、无法自动判断、正常停顿和特殊转场需要结合成片目审。',
       '', '## 逐项检查','']
    for e in qa['picture']:
        txt={'pass':'通过取样','manual':'由 Codex 复核','fail':'失败'}[e['state']]
        lines+=['- '+e['rule']+'　'+txt+'　'+str(len(e['frames']))+' 个采样帧']
    if 'measured'in qa:
        review=qa['measured'];audio_row=review['sound'];origins=review['origins']
        states={'pass':'通过','manual':'由 Codex 复核','fail':'失败','not_declared':'未声明','not_applicable':'不适用'}
        lines+=['','## 画面与原声复测','','事件以第 0 帧起算，所有区间均不含右端。状态与握点使用对应合成的局部帧。','']
        for row in qa['structural']['rules']:
            if row['rule'].split('-')[0]in ('R09','R10'):
                info=row['metrics']
                lines.append('- '+row['rule']+'　'+row['comp']+'　结构检查 '+str(info['frames'])+' 帧'+
                             ('，最大接触偏差 '+str(info['max_error_px'])+' px'if 'max_error_px'in info else '，状态段 '+str(len(info['phases']))))
        guard=qa['structural'].get('actors',{})
        if guard.get('sprites',{}).get('state')=='pass':
            sp=guard['sprites']
            lines.append(f"- R13　{sp['sequences']} 套序列，{sp['frames']} 张原帧，{sp['direct_layers']} 个直接层，{sp['full_actions']} 次完整动作。原件逐帧比对与 AE 原生属性复开通过。")
        if guard.get('facing',{}).get('state')=='pass':
            fc=guard['facing']
            lines.append(f"- R14　{fc['units']} 个实例，{fc['frames']} 个有效帧次，{len(fc['turns'])} 次转向，{fc['handoffs']} 次退场衔接，{fc['overlays']} 个附属层。请按转向帧复核入画、遮挡、暂停和受击。")
        for row in review['screen']:
            detail=('参考 '+str(row['reference'])+'，成片 '+str(row['output'])+'，依据 '+row['edge'] if row['rule']=='R06' else
                    '有效 '+str(row['measured'])+' / '+str(row['samples'])+'，最大偏差 '+str(row['max_px'])+' px')
            lines.append('- '+row['rule']+'　'+row['name']+'　'+states[row['state']]+'　'+detail)
            if row.get('reason'):lines.append('  - '+row['reason'])
        lines.append('- R11　素材来源　'+states[origins['state']]+('，核对 '+str(origins['files'])+' 个文件'if 'files'in origins else ''))
        lines.append('- R12　原声同步　'+states[audio_row['state']]+('，可测窗口最大偏移 '+str(audio_row['max_abs_ms'])+' ms'if audio_row.get('max_abs_ms')is not None else ''))
    missing=sorted(qa['structural']['not_declared']+qa.get('measured',{}).get('not_declared',[]))
    lines+=['','未声明的规则　'+('、'.join(missing) or '无'),'','## 目审提示','']
    for k,label in [('inspect_dark','黑场'),('inspect_bright','亮场'),('repeated_frames','重复帧')]:
        samples=qa['compare'][k]
        lines+=['- '+label+'　'+str(len(samples))+' 帧　'+str(samples[:16])]
    if qa['measured']['manual'] or qa.get('codex_review',{}).get('required'):
        lines+=['','由 Codex 查阅审片页提示，逐帧复核并记录修改。对未能测量的位置保留原始标记。']
    motion=qa['structural'].get('actors',{}).get('facing',{})
    if motion.get('turns')or motion.get('joins'):
        lines+=['','## 角色方向定位','','按第 0 帧起算。主片时间不唯一时请在本地合成核查。层号按 AE 面板从 1 开始。','',
               '| 主片帧 | 合成与图层 | 局部帧 | 事件与方向 |','| --- | --- | --- | --- |']
        def safe(x):return str(x).replace('|','｜').replace('\n',' ').replace('\r',' ')
        for row in sorted(motion['turns']+motion.get('joins',[]),key=lambda r:(r['master']is None,r['master'],r['comp'],r['ae_layer'])):
            state={'enter':'入场','exit':'退场','turn':'转身'}[row.get('event','turn')]
            info=state+('向右'if row['direction']=='right'else '向左')+('，透明帧查单层'if row['hidden']else'')
            timecode='单查'if row['master']is None else str(row['master'])
            lines.append(f"| {timecode} | {safe(row['comp'])} · 第 {row['ae_layer']} 层 · {safe(row['body'])} | {row['frame']} | {info} |")
    if qa.get('layer_index'):
        view=qa['layer_index']
        lines+=['','## 图层与战斗事件','',
                f"[图层索引](Preview/图层索引.html)含 {view['db']} 个合成和 {view['rows']} 个图层。编号按 AE 自上而下，从 1 起算。定位使用交付时的快照。",
                f"可定位 {view['events']} 个受击事件。{view['unlocated']} 个事件缺少唯一主片坐标，未画定位圈。"]
        fight=qa['structural'].get('combat',{})
        if fight.get('state')in ('pass','partial'):
            arms=fight['loadout'];fire=fight['fire']
            lines+=[f"- R15　{arms['tracks']} 名射手，{arms['switches']} 次武器变更。逐帧核对持枪，计数器按声明的有效区间检查。",
                    f"- R16　{fire['volleys']} 组发射，{fire['cores']} 道弹芯，{fire['carried_over']} 条弹道跨越换装帧。按弹芯图层逐帧检查 {fire['core_samples']} 个位置。"]
            if fight['continuous']:
                lines.append(f"- R17　{fire['hits']} 条弹道匹配命中，{fire['misses']} 条明确声明未击中。逐帧几何核对和实渲取样范围分开记录。")
            else:lines.append('- R17　'+fight['limit'])
        for batch in (b for item in qa['picture']for b in item.get('batches',[])):
            lines.append(f"- 独立关层共 {batch['requested']} 个采样，分 {batch['lanes']} 路。另核对 {len(batch['controls'])} 个未改动对照帧。")
    if qa.get('render_retries'):lines+=['',f"AE 有 {len(qa['render_retries'])} 次返回成功但未输出。已限次重试并校验文件，详见检查明细。"]
    lines+=['','[打开逐帧审片](Preview/逐帧审片.html)　[检查明细](checks.json)','','技术复核由 Codex 完成，定稿由用户决定。']
    write(d/'验收记录.md','\n'.join(lines)+'\n',new=True)

def publish(where,ver,remaining=None,previous=None,allowed=(),changes=(),full_scope=False):
    retry_start=len(RENDER_RETRIES)
    root,j,d,doc=prepared(where,ver)
    from lifecycle import unchanged,registry,record_check
    existing=registry(root)['units'].get('versions/'+ver)
    require(existing and existing['kind']=='version','缺少构建清单')
    unchanged(d,existing)
    require(read(d/'state.json')['stage']=='built','版本已经交付或已锁定')
    require(not any((d/k).exists()for k in ('Preview','AE工程.zip','checks.json','seal.json')),'已有交付文件，禁止覆盖')
    from preflight import layout
    qa={'version':ver,'structural':evaluate(doc),'text_layout':layout(doc,j)}
    require(qa['text_layout']['ok'],'文字布局需重新预检')
    if 'sprites'in doc.get('review',{}):
        from actors import source_receipt
        source_receipt(root,j,doc,read(d/'inputs.json'))
    require(not qa['structural']['failures'],'规则校验未通过')
    prev=None
    if previous:
        from lifecycle import verified
        verified(root,j,previous)
        _,_,prev,pdoc=prepared(where,previous)
        require(read(prev/'state.json')['stage']in('delivered','approved')and prev!=d,'请指定不同的已交付版本')
        qa['scope']=scope_diff(pdoc,doc,changes)
        if not full_scope:
            require(allowed and not qa['scope']['unexpected'],'未声明允许改变的帧段或合成 '+str(qa['scope']['unexpected']))
            require(all(0<=a<b<=j['frames']for a,b in allowed),'区间非法')
        qa['revision']={'base':previous,'allowed':allowed,'full_scope':bool(full_scope)}
    with scratch(root,'publish')as tmp:
        result=tmp/'results';result.mkdir()
        pv=result/'Preview';pv.mkdir()
        approved=result/'AE工程.zip'
        source=tmp/'unpack';source.mkdir()
        qa['package']=package(root,j,doc,d,source,approved)
        aep=source/'AE/Master.aep'
        raw=render(root,aep,tmp/'native.mp4',j)
        single=pv/'成片.mp4';pair=pv/'左右对照.mp4'
        qa['audio']=compose_audio(j,root,raw,single)
        check_stream(single,j)
        qa['picture']=pixel_check(root,j,doc,aep,single,tmp)
        failures=[row for row in qa['picture']if row['state']=='fail']
        if failures:
            record_check(root,ver,'failed',qa)
            raise Problem('画面验收失败，保留工作区供复核 '+str(failures[:4]))
        ref=reference(root,j)
        qa['clock']=combine(j,ref,single,pair)
        from audit import evidence
        qa['measured']=evidence(root,j,doc,read(d/'inputs.json'),single,pair)
        if qa['measured']['failures']:
            record_check(root,ver,'failed',qa)
            raise Problem('成片事件、位置或原声复测失败 '+str(qa['measured']['failures'][:5]))
        qa['compare']=compare(j,ref,single,pair,windows=doc.get('review',{}).get('alignment',[]))
        if prev:
            left=contained(prev,'Preview/成片.mp4');joined=pv/'修订对照.mp4'
            combine(j,left,single,joined)
            qa['revision']['comparison']=compare(j,left,single,joined,allowed,not full_scope)
            for i,(a,b)in enumerate(allowed):
                part=combine(j,left,single,pv/f'修改片段-{i+1:02}.mp4',max(0,a-round(j['fps']*.5)),min(j['frames'],b+round(j['fps']*.5)))
                qa['revision'].setdefault('excerpts',[]).append(part)
        from layer_index import generate
        qa['layer_index']=generate(pv/'图层索引.html',j,doc,read(d/'build.json')['native'],qa['structural'])
        viewer(j,pv,doc,prev,qa)
        from casebook import guidance
        qa['codex_review']=guidance(qa['measured']['screen'],qa['picture'],qa['compare'],qa['measured']['sound'])
        if qa['text_layout']['requires_review']:
            qa['codex_review'].update(required=True,action='recheck',text_warnings=qa['text_layout']['warnings'])
        qa['manual_review_required']=qa['codex_review']['required']
        qa['note']='项目结构、画面证据、主观美术分开确认。不能把检查结果换算成还原率。'
        if len(RENDER_RETRIES)>retry_start:qa['render_retries']=RENDER_RETRIES[retry_start:]
        dump(result/'checks.json',qa,new=True);make_report(j,result,qa)
        prepared(where,ver)
        unchanged(d,existing)
        require(sha(aep)==sha(d/'AE/Master.aep'),'搬迁渲染期间工程发生变化')
        for p in check_tree(result):copynew(p,contained(d,p.relative_to(result).as_posix()))
    atomic(d/'state.json',dict(id=j['id'],version=ver,stage='delivered',title=j['title']))
    seal_version(root,j,ver)
    from lifecycle import own
    own(root,d,'version')
    return {'version':ver,'folder':str(d),'single':str(d/'Preview/成片.mp4'),'compare':str(d/'Preview/左右对照.mp4'),
            'proof':str(d/'验收记录.md'),'review':str(d/'Preview/逐帧审片.html'),'layers':str(d/'Preview/图层索引.html'),'zip':str(d/'AE工程.zip'),
            'checks':qa['picture'],'manual':qa['measured']['manual'],'codex_review':qa['codex_review'],
            'status':'已渲染，先由 Codex 检查疑点'if qa['codex_review']['required']else '已完成技术检查，待正常播放复核'}
def seal_version(root,j,ver):
    d=get_version(root,ver)
    files=inventory(d,('seal.json',))
    dump(d/'seal.json',{'id':j['id'],'version':ver,'files':files,'key':fingerprint(files)},new=True)


def deliver_native(folder,ref,comp,info):
    """Round-trip a freshly adopted project, keeping its native graph intact."""
    from analysis import analyze
    expected=folder/'AE/Master.aep'
    require(expected.resolve()==expected and expected.is_file() and info['source_unchanged'],'来源未核验')
    idx=read(contained(folder,'native-index.json'))
    require(sha(expected)==idx['aep_sha256'] and sha(ref)==idx['reference']['sha256'],'副本或参考片有变化')
    root=folder/'Review'
    analyze(root,ref,comp)
    _,j=project(root,True)
    target=idx['target']
    require(target['name']==comp and (target['frames'],target['width'],target['height'])==
            (j['frames'],j['width'],j['height']) and abs(target['fps']-j['fps'])<.001,
            '参考片画幅、帧率或时长和目标合成不匹配，未渲染')
    preview=folder/'Preview'
    preview.mkdir()
    archive=folder/'AE验证中.partial'
    payload={p.relative_to(folder).as_posix():sha(p) for p in check_tree(folder/'AE')}
    require(payload=={'AE/Master.aep':idx['aep_sha256'],**{'AE/Media/'+n:h for n,h in idx['media_sha256'].items()}},'工程副本清单发生变化')
    # The delivered archive contains neither the inspection report nor local logs.
    with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED) as bundle:
        for n in sorted(payload):
            bundle.write(contained(folder,n),n)
    with scratch(root,'relocate') as tmp:
        with zipfile.ZipFile(archive) as bundle:
            require(bundle.namelist()==sorted(payload) and bundle.testzip() is None,'解压清单有差异')
            for n,digest in payload.items():
                path=contained(tmp,n)
                path.parent.mkdir(exist_ok=True,parents=True)
                with bundle.open(n) as a,path.open('xb') as b:shutil.copyfileobj(a,b)
                require(sha(path)==digest,'解压内容有变化')
        aep=tmp/'AE/Master.aep'
        report=probe_aep(root,aep)
        require(not report['missing'] and not report['outside'],'移机后素材缺失或引用了包外文件')
        raw=render(root,aep,tmp/'native.mp4',j,comp=comp)
        require(all(sha(contained(tmp,n))==digest==sha(contained(folder,n)) for n,digest in payload.items()),'实渲期间工程或素材发生变化')
        clean=preview/'成片.mp4'
        pair=preview/'左右对照.mp4'
        sound=compose_audio(j,root,raw,clean)
        check_stream(clean,j)
        source=reference(root,j)
        combine(j,source,clean,pair)
        verify=compare(j,source,clean,pair)
        require(sha(ref)==j['reference_sha256'],'参考片发生变化')
    doc=dict(ver='AEP',master='native',comps=[dict(id='native',marks=[])])
    viewer(j,preview,doc,None,dict(compare=verify))
    flags=[k for k in ('inspect_dark','inspect_bright','repeated_frames') if verify[k]]
    record=dict(package_sha256=sha(archive),movie_sha256=sha(clean),files=len(payload),audio=sound,
                reopened=report,comparison=verify,review_flags=flags,scope='素材与时钟、左右画面同步、异常帧。外部工程的视觉意图和特效需要另行确认。')
    archive.rename(folder/'AE工程.zip')
    dump(folder/'delivery.json',record,new=True)
    return record
