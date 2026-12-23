"""Start an isolated AE instance, save a native AEP, and verify saved edits in a disposable copy."""
from core import *
from timeline import *
from contextlib import contextmanager

def host():
    ae=find_ae();require(ae and os.name=='nt','需要本机 After Effects。可用 AE_STUDIO_HOST 指定 Support Files 目录。')
    return ae
def invoke(args,cwd,timeout=5400):
    cmd=[str(s)for s in args]
    if Path(cmd[0]).name.casefold()=='afterfx.com' and '-r' in cmd and '-noui' not in cmd:
        cmd.insert(cmd.index('-r'),'-noui')
    try:
        # Adobe helpers can outlive the caller. Use Adobe's stable directory, not a disposable cwd.
        # All file arguments are absolute. Never redirect handles to project logs.
        from render_guard import ae_slot,inspect_output
        with ae_slot():
            if Path(cmd[0]).name.casefold()=='aerender.exe' and '-output'in cmd:
                with tempfile.TemporaryFile()as log:
                    r=subprocess.run(cmd,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                            cwd=host(),timeout=timeout,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                    if r.returncode==0:
                        log.seek(0);inspect_output(cmd,log.read())
            else:
                r=subprocess.run(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                      cwd=host(),timeout=timeout,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        return r.returncode
    except subprocess.TimeoutExpired as ex:
        raise Problem('AE 执行超时，已保留独立工作区。请核对本次进程与可用资源。')from ex

def testjsx(root,body,prefix,marker):
    with scratch(root,prefix)as work:
        script=work/'host.jsx'
        script.write_text(body,encoding='utf-8-sig')
        result=invoke([host()/'AfterFX.com','-m','-r',script],root)
        failures=[p.stem for p in work.glob('ERROR*.aep')]
        require(not failures,'AE 检查未通过 '+', '.join(failures))
        proof=work/'proof.aep'
        require(result==0 and proof.is_file(),f'AE 未完成或当前环境拒绝启动空白实例，返回码 {result}')
        data=proof.read_bytes()
        require(marker in data,'没有找到保存并重开的完成标志')
        return data
def proof_actions(doc):
    """Choose concrete, reversible proof edits based on the declared scene contracts."""
    from rules import loc,find
    actions={}
    def include(op,cid,key,**more):
        if op in actions:return
        c=loc(doc,cid);layer=find(c,key)
        actions[op]=dict(op=op,comp='AS.C.'+cid,index=len(c['layers'])-next(i for i,row in enumerate(c['layers'])if row is layer),**more)
    for r in doc.get('checks',[]):
        if r['type']=='skills' and len(r['slots'])>=2:
            s=r['slots'];pick=r['selected'];x=s[pick];other=s[(pick+1)%len(s)]
            if x['icon']!=other['icon']:include('icon',x['card'],x['icon_layer'],target=other['icon'])
            include('switch',r['comp'],r['selected_layer'])
        elif r['type']=='cast':
            include('switch',r['comp'],r['slots'][r['selected']]['placement'])
        elif r['type']=='drive':
            for w in r['wheels']:
                layer=find(loc(doc,r['comp']),w['layer'])
                if keyed(layer['r'])and len(layer['r'])>1:
                    include('wheel',r['comp'],w['layer'])
    return list(actions.values())

def native(root,folder,doc,j,reopen=False,*,from_copy=None):
    aep=contained(folder,'Master.aep')
    require(reopen==aep.exists(),'禁止覆盖工程或工程不存在')
    before=sha(aep)if reopen else None
    from actors import for_native
    guard=for_native(doc)
    from live import compile_live
    rig=compile_live(doc)
    require(from_copy is None or (rig and not reopen and from_copy.parent==folder and from_copy.name=='Unlinked.aep' and not link(from_copy) and from_copy.is_file()),'只支持同一独立新目录的未联动副本')
    payload={**doc,'actorGuard':guard,'fps':j['fps'],'base':folder.as_posix(),'reopen':reopen,'trials':proof_actions(doc),'rig':rig,'fromCopy':from_copy.as_posix() if from_copy else None}
    body=(HOME/'templates/engine.jsx').read_text('utf-8-sig').replace('/*DATA*/',json.dumps(payload,ensure_ascii=True,allow_nan=False,separators=(',',':')))
    body=body.replace('/*LIVE*/',(HOME/'templates/live.jsx').read_text('utf-8-sig'),1)
    body=body.replace('/*TRIALS*/','\n'.join((HOME/'templates'/f).read_text('utf-8-sig')for f in ('live_formation.jsx','live_trials.jsx')),1)
    body=body.replace('/*FOCUS*/',(HOME/'templates/live_focus.jsx').read_text('utf-8-sig'),1)
    body=body.replace('/*ACTORS*/',(HOME/'templates/actors.jsx').read_text('utf-8-sig'),1)
    data=testjsx(root,body,'editcheck',b'AE_STUDIO_EDIT_PROOF_DONE')
    m=re.search(rb'KPAUDIT_C(\d+)_L(\d+)_K(\d+)_T(\d+)_S(\d+)_E(\d+)_M(\d+)_EDIT(\d)(\d)',data)
    require(m and aep.exists(),'未收到 AE 校验结果')
    metrics=dict(zip(('comps','layers','keys','text','shape','effects','footage','position_test','text_test'),map(int,m.groups())))
    require(metrics['comps']==len(doc['comps'])and metrics['layers']==sum(len(c['layers'])for c in doc['comps']) and metrics['footage']==len(doc['assets']),'实际 AE 结构与描述不一致')
    require(not before or sha(aep)==before,'被测工程异常变化')
    if rig:
        binding=re.search(rb'ASLIVE_(\d+)_(\d+)_(\d+)_(\d+)_END',data)
        want=rig['summary']
        require(binding and list(map(int,binding.groups()[:3]))==[want[q]for q in ('bound_layers','expressions','controls')],'未拿到完整的 AE 表达式回执')
        metrics['live']=dict(want,native_samples=int(binding[4]),bank_layers=sum(len(b['clips'])for b in rig['banks']))
        trials=re.search(rb'ASDRILL_(\d+)_END',data)
        require(trials and int(trials[1])==len(rig['drills']),'未通过原生改键联动检查')
        metrics['edit_trials']={kind:sum(t['kind']==kind for t in rig['drills']) for kind in ('gun','fire','contact','turn')}
        metrics['comps']+=len(rig['banks'])
        metrics['layers']+=metrics['live']['bank_layers']
        metrics['effects']+=want.get('controls',0)
        if 'formations'in rig:
            rows=rig['formations']
            match=re.search(rb'ASLANES_(\d+)_(\d+)_(\d+)_(\d+)_(\d+)_END',data)
            frames=sum(r['end']-r['start'] for r in rows)
            pairs=sum((r['end']-r['start'])*(len(r['actors'])-1)for r in rows)
            require(match and int(match[1])==frames and int(match[2])==pairs,'未通过 AE 逐帧队形复核')
            metrics['formations']=dict(groups=len(rows),frames=frames,pairs=pairs,min_x=int(match[3])/100,
                                       max_x=int(match[4])/100,max_y=int(match[5])/100)
        if 'focus'in rig:
            focus=re.search(rb'ASFOCUS_(\d+)_(\d+)_(\d+)_END',data)
            rows=rig['focus']['items']
            require(focus and int(focus[1])==len(rows)and int(focus[2])==sum(len(r['expr'])for r in rows)and int(focus[3])==3*int(focus[2]),'轻量预览没有通过原生重开检查')
            metrics['focus']=dict(layers=len(rows),expressions=int(focus[2]),samples=int(focus[3]),name=rig['focus']['name'])
            metrics['comps']+=1
            metrics['layers']+=len(rows)
    if guard:
        receipt=re.search(rb'KPACTORS_(\d+)_(\d+)_(\d+)_(\d+)_(\d+)_(\d+)_(\d+)_END',data)
        require(receipt and list(map(int,receipt.groups()))==guard['expected'],'AE 未完整核实受保护序列与转向帧')
        metrics['actors']=dict(zip(('sequences','direct_layers','body_layers','effective_frames','turns','mirrored_frames','overlays'),map(int,receipt.groups())))
    return dict(metrics,layer_names_and_indices_verified=True,extra_edit_tests=[row['op']for row in payload['trials']],checked_all_media_local=True,opened_after_save=True,edits_saved_in_test_copy=True,original_sha256=sha(aep))

def probe_aep(root,aep):
    f=absolute(aep)
    require(f.is_file()and f.suffix.lower()=='.aep'and not link(f),'请指定授权检查的 AEP')
    before=sha(f)
    template=(HOME/'templates/inspect.jsx').read_text('utf-8-sig')
    body=template.replace('/*INPUT*/',json.dumps(f.as_posix(),ensure_ascii=True))
    raw=testjsx(root,body,'inspect',b'AEINSPECT_')
    m=re.search(rb'AEINSPECT_C(\d+)_L(\d+)_T(\d+)_A(\d+)_F(\d+)_M(\d+)_O(\d+)_V(\d+)',raw)
    require(m and sha(f)==before,'副本检查失败')
    report=dict(zip(('comps','layers','text','animated_layers','footage','missing','outside','video_sources'),map(int,m.groups())))
    return dict(report,source_unchanged=True,sha256=before,scope='工程结构与素材引用，序列中间缺帧和实际画面需另检')
def get_version(root,version):
    return contained(root,'versions/'+name(version))

def validate_sources(root,j,doc,source):
    metrics=structural(doc,j)
    integrity=media_check(doc,source)
    for a in doc['assets']:
        if a['path'].lower().endswith('.wav') and j.get('source_audio'):
            mix=sha(contained(root,'media/mix.wav'))
            require(integrity[a['path']]==mix==j.get('mix_sha256',mix),'工程原声和参考片的对齐音频不一致')
        if len(a['id'])<=40:
            spec=contained(root,'specs/source-'+a['id']+'.json')
            if spec.exists():
                record=read(spec)
                require(record['asset']['path']==a['path'] and [integrity[k]for k in media_paths(a)]==record['sha256'],'已登记素材与实际字节不一致 '+a['id'])
    from audit import preflight
    metrics['review']=preflight(root,j,doc,integrity)
    return metrics,integrity

def build(where,plan,ver,remaining=None,source=None):
    root,j=project(where,True);name(ver);host()
    base=absolute(source or root/'media')
    version=get_version(root,ver)
    require(not version.exists(),'该版已存在，请使用新编号')
    doc=normalize(root,j,read(plan),ver)
    from preflight import layout,measure
    text=layout(doc,j)
    require(text['ok'],'文字安全区需复核，先运行 repair '+str(text['issues'][:4]))
    regions=measure(doc)
    require('error' not in regions,regions.get('error'))
    metrics,files=validate_sources(root,j,doc,base)
    from rules import evaluate
    qa=evaluate(doc)
    from lifecycle import record_check
    record_check(root,ver,'failed' if qa['failures']else 'preflight',qa)
    require(not qa['failures'],'结构检查未通过 '+str(qa['failures'][:4]))
    require(shutil.disk_usage(root).free>sum((base/k).stat().st_size for k in files)+250*1024**2,'没有足够的工程制作空间')
    version.mkdir()
    bundle=version/'AE'
    bundle.mkdir()
    dump(version/'source.json',doc,new=True)
    dump(version/'inputs.json',files,new=True)
    dump(version/'state.json',{'id':j['id'],'version':ver,'stage':'building','title':j['title']},new=True)
    for rel,h in files.items():
        dest=copynew(contained(base,rel),contained(bundle,'Media/'+rel))
        require(sha(dest)==h,'复制过程中素材变化')
    try:
        result=native(root,bundle,doc,j)
        require(metrics.get('transform_keys',0)<=result['keys'],'实际关键帧缺失')
    except Exception:
        atomic(version/'state.json',dict(id=j['id'],version=ver,stage='failed',title=j['title']))
        from lifecycle import own
        try:own(root,version,'version')
        except Exception:pass
        raise
    actor_help=''
    if 'sprites'in doc.get('review',{}):
        actor_help+='\n本工程保护原始序列。保留 Media 全部文件及顺序，按脚点和动作锚点调整位置。特效和文字在独立层修改。\n'
    if result.get('live',{}).get('facing'):
        actor_help+='\n转向在身体预合成的缩放表达式上，底层保留方向用的保持关键帧或静态值。选身体或独立轨迹按 P 改路线，停下后保持上一次朝向，离场继承尾帧。请勿改原序列或翻转整层血条。\n'
    if 'combat'in doc.get('review',{}):
        if result.get('live',{}).get('volleys'):
            actor_help+='\n按 P 改角色和目标路径。首个持枪层的「武器档位」使用保持关键帧，发射时锁定弹型。弹道层可指定受击对象和命中偏移，受击层有「定点爆炸」。新增开火、增减弹数或改命中时间时要另调时间轴。\n'
        else:actor_help+='\n此工程保留已编排的分段弹道，未指定完整绑定关系，修改换装或路径后请复核弹道和命中。\n'
    if result.get('focus'):
        actor_help+='\n在源合成改位置，打开「'+result['focus']['name']+'」短循环只看选中路径。回 MASTER 检查完整画面和声音。\n'
    write(bundle/'打开工程.md',f"""# {j['title']} · {ver}

双击 Master.aep，在项目面板打开 MASTER。AE 的时间轴从第 0 帧开始，共 {j['frames']} 帧，{j['rate']} fps，{j['width']} × {j['height']}。

双击文字层可修改文案。选择图层，按 U 检查关键帧，按 M 查看遮罩，按 P、S、R 分别查看位置、缩放、旋转。更换序列时请核对首帧、帧率、总帧数与循环。切换版本前，先确认你对当前文件的修改已得到保留。
{actor_help}
转移时保留 Master.aep 和 Media。位图可替换，图内像素没有自动分解为骨骼。已使用的字体需在打开工程的电脑上可用。
""",new=True)
    dump(version/'build.json',dict(expected=metrics,native=result,dependencies=len(files),preflight=qa,source_sha256=sha(version/'source.json'),asset_manifest=sha(version/'inputs.json')),new=True)
    atomic(version/'state.json',dict(id=j['id'],version=ver,stage='built',title=j['title']))
    from lifecycle import own
    own(root,version,'version')
    return {'aep':str(bundle/'Master.aep'),'audit':result,'files':len(files),'pending_visual_checks':qa['pending'],'review':metrics['review'],'text':text,'automatic_regions':regions}

def prepared(where,ver,check_reference=True):
    root,j=project(where,check_reference)
    d=get_version(root,ver)
    info=read(contained(d,'state.json'))
    require(info['id']==j['id']and info['version']==ver and info['stage']in ('built','delivered','approved'),'版本未构建成功')
    buildinfo=read(contained(d,'build.json'))
    require(sha(contained(d,'source.json'))==buildinfo['source_sha256']and sha(contained(d,'inputs.json'))==buildinfo['asset_manifest'],'时间轴或素材清单变化')
    aep=contained(d,'AE/Master.aep')
    require(sha(aep)==buildinfo['native']['original_sha256'],'用户修改过工程，须保留并重新确认或按新版本导入')
    for rel,h in read(d/'inputs.json').items():require(sha(contained(d,'AE/Media/'+rel))==h,'依赖素材有变化 '+rel)
    return root,j,d,read(d/'source.json')
def render(root,src,dest,j,first=0,end=None,comp='MASTER'):
    end=j['frames']if end is None else end
    require(0<=first<end<=j['frames'],'渲染区间不合法')
    require(src.is_file() and not dest.exists(),'没有源工程或目标已存在')
    dest.parent.mkdir(parents=True,exist_ok=True)
    command=[host()/'aerender.exe','-project',src,'-comp',comp,'-s',first,'-e',end-1,'-output',dest,'-mfr','ON','32','-mem_usage','20','45']
    status=invoke(command,root)
    if status==0 and not dest.exists():
        # Wait briefly for a delayed close. No retries on an error code, partial clip or changed path.
        for _ in range(5):
            time.sleep(.25)
            if dest.exists():break
        if not dest.exists() and not link(dest) and contained(dest.parent,dest.name)==dest:
            row=dict(comp=comp,first=first,end=end,reason='AE 返回 0 但未输出',retry=1,validated=False)
            RENDER_RETRIES.append(row)
            status=invoke(command,root)
        else:row=None
    else:row=None
    require(status==0 and dest.is_file()and dest.stat().st_size>256,f'AE 渲染未生成 MP4，返回码 {status}。检查 AE 默认输出格式和日志。')
    v=video(probe(dest,count=True))
    require(int(v['nb_read_frames'])==end-first and abs(rate(v['avg_frame_rate'])-j['fps'])<.002,'渲染帧数或帧率错误')
    if comp=='MASTER':require(v['width']==j['width'] and v['height']==j['height'],'AE 输出尺寸不符')
    if row is not None:row['validated']=True
    return dest
def range_render(where,ver,a,b,remaining=None,comp='MASTER'):
    root,j,d,doc=prepared(where,ver)
    require(comp in {c['name']for c in doc['comps']},'未知合成')
    dest=contained(root,'checks/'+ver+'-'+str(a)+'-'+str(b)+'-'+uuid.uuid4().hex[:8]+'.mp4')
    # Render a temporary clone. aerender logs must not change the approved version.
    with scratch(root,'clip')as p:
        temp=clone_ae(d,p)
        render(root,temp,p/'range.mp4',j,a,b,comp)
        copynew(p/'range.mp4',dest)
    from lifecycle import own
    own(root,dest,'temporary')
    return {'clip':str(dest),'start':a,'end_exclusive':b,'comp':comp}
def clone_ae(d,work):
    for f in check_tree(d/'AE'):
        if f.parent==d/'AE' and re.fullmatch(r'gude-\d{4}-\d{2}-\d{2}\.log',f.name):continue
        copynew(f,contained(work,'AE/'+f.relative_to(d/'AE').as_posix()))
    return work/'AE/Master.aep'
def rough(where,plan,label,source=None,at=None,interval=None):
    """Try a full film, interval or ordered poses in an isolated workspace. Never make a version."""
    from rules import evaluate,loc
    from lifecycle import own
    root,j=project(where,True);name(label)
    require(not (at and interval),'逐帧预览与连续片段不可同时指定')
    src=absolute(source or root/'media')
    doc=normalize(root,j,read(plan),label)
    metrics,files=validate_sources(root,j,doc,src)
    structure=evaluate(doc)
    require(not structure['failures'],'预检失败 '+str(structure['failures'][:5]))
    a,b=interval or (0,j['frames'])
    require(0<=a<b<=j['frames'],'预演帧段越界')
    if at:
        require(1<=len(at)<=256 and all(type(t)is int and 0<=t<j['frames'] for t in at)and
                all(left<right for left,right in zip(at,at[1:])),'试做帧号应递增、不重复且不超过 256 张')
        old=loc(doc,doc['master'])
        old['name']='试做源合成 '+doc['master']
        temp_id='probe'+uuid.uuid4().hex
        b=len(at)
        w,h=j['width'],j['height']
        wrapper=layer(dict(src=doc['master'],name='试做抽帧',p=[w/2,h/2],remap=[[i,f]for i,f in enumerate(at)]),b,w,h)
        doc['comps'].append(dict(id=temp_id,name='MASTER',w=w,h=h,n=b,folder='s',marks=[],layers=[wrapper]))
        doc['master']=temp_id
    clip=contained(root,'checks/'+label+'-'+str(a)+'-'+str(b)+'-'+uuid.uuid4().hex[:8]+'.mp4')
    screen=[];pictures=[]
    with scratch(root,'rough')as work:
        loc_ae=work/'AE';loc_ae.mkdir()
        for rel,digest in files.items():
            dst=copynew(contained(src,rel),contained(loc_ae,'Media/'+rel))
            require(sha(dst)==digest,'预演素材发生变化 '+rel)
        proof=native(root,loc_ae,doc,j)
        output=render(root,loc_ae/'Master.aep',work/'rough.mp4',j,a,b)
        if not at and (a,b)==(0,j['frames']):
            from analysis import reference
            from probes import measure,summarize
            from vision import pixel_check
            screen=summarize(measure(j,doc.get('review',{}).get('probes',[]),reference(root,j),output))
            pictures=pixel_check(root,j,doc,loc_ae/'Master.aep',output,work)
        copynew(output,clip)
    own(root,clip,'temporary')
    from casebook import guidance
    return dict(codex_review=guidance(screen,pictures),clip=str(clip),kind='rough',version_created=False,frames=b-a,selected=at or [],
                interval=None if at else [a,b],native=proof,origins=metrics['review']['origins'],picture=pictures,screen=screen,
                failures=[row for row in pictures+screen if row['state']=='fail'],
                note='试做画面只用于审片。抽帧和分段不执行整片验收，不证明原声同步。')

