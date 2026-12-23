"""Non-destructive actor policy, cross-file custody, structural and native witnesses."""
from collections import Counter
from core import *
from timeline import keyed,media_paths,vec
from turns import compute,_parents,value

KEYS=('sprites','facing')

def attach_registered(root,doc):
    """Freeze the policy of newly staged sequences. Existing project records are never rewritten."""
    view=doc['review']
    require(isinstance(view,dict),'review 应为对象')
    registered=[];actions=[];orientations={}
    for a in doc['assets']:
        ident=a['id']
        if not root:continue
        first=safe_parts(a['path'])[0]
        if first!=ident and re.fullmatch(r'[a-zA-Z0-9_-]{1,40}',first):
            alias=contained(root,'specs/source-'+first+'.json')
            if alias.is_file():
                require(read(alias).get('sequence_use')not in ('original','action','exit'),'不能以其他编号引用已保护的序列目录 '+first)
        if not isinstance(ident,str)or not re.fullmatch(r'[a-zA-Z0-9_-]{1,40}',ident):continue
        file=contained(root,'specs/source-'+ident+'.json')
        if not file.is_file():continue
        cfg=read(file)
        use=cfg.get('sequence_use')
        if use is None:continue
        require(use in ('original','action','exit','custom'),'未识别的原帧使用声明')
        if use=='custom':continue
        require(a['n']>0 and cfg['asset']['path']==a['path'],'不得把受保护的动作改为静帧或换源 '+ident)
        registered.append(ident)
        if use in ('action','exit'):actions.append(ident)
        if 'drawn_facing'in cfg:orientations[ident]=cfg['drawn_facing'],use=='exit'
    if not registered:return
    policy=view.setdefault('sprites',{'assets':sorted(registered)})
    require(isinstance(policy,dict),'受保护的原序列不能关闭')
    require(set(registered)<=set(policy.get('assets',registered)),'原帧保护范围被缩小')
    existing=policy.get('actions',[])
    require(isinstance(existing,list) and len(existing)==len(set(existing)),'请明确保护的单次动作，且不要重复')
    policy['actions']=sorted(set(existing)|set(actions))
    if orientations:register_bodies(doc,orientations)

def register_bodies(doc,orientations):
    cfg=doc['review'].setdefault('facing',{})
    require(isinstance(cfg,dict),'不能关闭已登记的朝向')
    native=cfg.setdefault('native',{})
    require(isinstance(native,dict)and isinstance(cfg.get('exits',[]),list),'朝向和退场声明格式错误')
    exits=cfg.get('exits',[])[:]
    used=set()
    for c in doc['comps']:
        keys={l['src']for l in c['layers']if l.get('src')in orientations}
        if not keys:continue
        modes={orientations[k]for k in keys}
        cid=c['id']
        require(len(modes)==1 and cid!=doc['master'],'行进、退场或原始朝向不同的动作应分别预合成 '+cid)
        side,is_exit=modes.pop()
        require(native.setdefault(cid,side)==side,'原画朝向与登记不一致 '+cid)
        if is_exit and cid not in exits:exits.append(cid)
        used.update(keys)
    require(used==set(orientations),'有原画方向已登记但未挂载的动作')
    if exits:cfg['exits']=exits

def policy(doc):
    view=doc.get('review',{})
    if 'sprites'not in view:return {},set()
    cfg=view['sprites']
    require(isinstance(cfg,dict)and set(cfg)<={'assets','actions'},'原帧保护只接收 assets、actions')
    all_seq={a['id']:a for a in doc['assets']if a['n']}
    names=cfg.get('assets',list(all_seq));actions=cfg.get('actions',[])
    require(isinstance(names,list)and names and all(isinstance(k,str) for k in names)and len(set(names))==len(names)
            and set(names)<=set(all_seq),'未声明有效序列、指定了静帧或重复保护')
    require(isinstance(actions,list)and len(set(actions))==len(actions)and set(actions)<=set(names),'完整动作必须属于保护的序列')
    return {k:all_seq[k]for k in names},set(actions)

def sprites(doc):
    assets,actions=policy(doc)
    counts=Counter();full=0
    for c in doc['comps']:
        for i,l in enumerate(c['layers']):
            if l.get('src')not in assets:continue
            k=l['src'];a=assets[k];n=a['n']
            label='R13 '+c['id']+' / '+str(l.get('id',i))+' / '+k+' '
            require(l.get('kind')=='src' and l.get('visible',True) is True,label+'原序列被隐藏或代换')
            require(vec(l['s'],2)and 0<l['s'][0]and abs(l['s'][0]-l['s'][1])<1e-5,
                    label+'只允许直接层静态正向等比缩放。把转向放在身体预合成外')
            require(l['o']==100 and l['r']==0 and not any(l.get(f)for f in (
                'remap','mask','cutout','motion','effects','adjust','proxy','track_matte','time_reverse','frame_blending','expression'))
                and l.get('mode','NORMAL')=='NORMAL'and l.get('stretch',100)==100,
                label+'不得裁切、调色、旋转、混合、模糊、变速或重映射原帧')
            require(0<=l['f']-l['start']<n*a['loop']and l['t']-l['start']<=n*a['loop'],label+'动作取帧越界')
            if k in actions:
                require(l['start']==l['f']and l['t']-l['f']==n,label+'单次动作必须从首帧开始，完整播放一次')
                full+=1
            for _,parent in _parents(c,l):
                require(parent['r']==0,label+'原帧的直接父级不可旋转')
                scale=parent['s']
                for x,y in ([row[1:]for row in scale]if keyed(scale)else[scale]):
                    require(min(x,y)>=0 and abs(x-y)<1e-5,label+'直接层的父级不可镜像或拉伸原序列')
                # The out-point is exclusive. A closing key at t may reach zero after the final cel.
                times={l['f'],l['t']-1}
                if keyed(scale):times.update(k[0]for k in scale if l['f']<=k[0]<l['t'])
                require(all(min(value(parent,'s',f))>0 for f in times),label+'有效帧期间父级不能缩至零')
            counts[k]+=1
    require(set(counts)==set(assets),'原序列存在未挂接的素材')
    return dict(rule='R13',state='pass',sequences=len(assets),frames=sum(a['n']for a in assets.values()),
                direct_layers=sum(counts.values()),full_actions=full,per_asset=dict(counts),
                note='直接层与时序验证。来源字节和 AE 复开另列证据。')

def source_receipt(root,j,doc,files):
    """Check original members, order, lengths, loop and metadata even without an art allowlist."""
    from provenance import source_check
    assets,actions=policy(doc)
    if not assets:return dict(rule='R13',state='not_declared')
    permitted={};subset={}
    for key,a in assets.items():
        record=read(contained(root,'specs/source-'+name(key)+'.json'))
        spec=record['asset']
        require(all(spec[k]==a[k]for k in ('id','path','n','loop','size')),'R13 原帧数、尺寸、循环或绑定已改变 '+key)
        require(record.get('sequence_use')not in ('action','exit') or key in actions,'R13 不能降级单次动作 '+key)
        role=name(record['catalog'])
        db=read(contained(root,'analysis/assets-'+role+'.json'))
        require(type(record['index'])is int and 0<=record['index']<len(db['items']),'序列编号越界')
        item=db['items'][record['index']]
        require(item['kind']=='sequence' and not item.get('gaps') and item['members']==record['names']
                and len(set(x.casefold()for x in record['names']))==len(record['names']),'R13 缺帧、重复或次序变化 '+key)
        group=permitted.setdefault(role,dict(name=Path(db['source']).name,assets={}))
        if db.get('zip_sha256'):group['zip_sha256']=db['zip_sha256']
        group['assets'][key]=a['n']
        for rel in media_paths(a):
            require(rel not in subset and rel in files,'R13 原帧路径缺失或重复 '+rel)
            subset[rel]=files[rel]
    partial=dict(assets=list(assets.values()),review={'sources':permitted})
    result=source_check(root,{**j,'source_audio':False},partial,subset)
    return dict(rule='R13',state='pass',frames=len(subset),digest=result['verified_hashes'],catalogs=result['catalogs'])

def reports_for(doc):
    view=doc.get('review',{})
    results={}
    for name,rule,fn in [('sprites','R13',sprites),('facing','R14',compute)]:
        if name not in view:
            results[name]=dict(rule=rule,state='not_declared')
            continue
        try:
            results[name]=fn(doc)
        except (KeyError,IndexError,ValueError,TypeError,AttributeError,OverflowError)as ex:
            results[name]=dict(rule=rule,state='fail',reason=str(ex))
    return results

def reason(row):
    return row.get('reason')or(str(row.get('bad_units',0))+' 个异常实例 '+str(row.get('issues',[])[:3]))

def require_pass(doc):
    reports=reports_for(doc)
    for r in reports.values():require(r['state']!='fail',r['rule']+' '+reason(r))
    return reports

def repair_turns(doc,log):
    if 'facing'not in doc.get('review',{}):return
    before=compute(doc)
    if before['state']=='pass':return
    compute(doc,repair_log=log,only={(row['comp'],row['index'])for row in before['issues']})
    after=compute(doc)
    require(after['state']=='pass','无法唯一修复所有朝向 '+reason(after))

def merge(view,extra):
    for k in KEYS:
        if k in extra:
            require(k not in view or view[k]==extra[k],'补测不可覆盖已登记的原帧或朝向规则 '+k)
            view[k]=extra[k]

def for_native(doc):
    if not any(k in doc.get('review',{})for k in KEYS):return None
    report=require_pass(doc)
    specs,actions=policy(doc)
    layers=[]
    if 'facing'in doc['review']:compute(doc,collect=layers)
    return dict(assets=sorted(specs),actions=sorted(actions),instances=layers,
                expected=[len(specs),report['sprites'].get('direct_layers',0),len(layers),
                          report['facing'].get('frames',0),len(report['facing'].get('turns',[])),
                          report['facing'].get('mirrored_frames',0),report['facing'].get('overlays',0)])

def inspect_version(root,ver,extra=None,native_test=False,pixels=False):
    """Read only. A separate temporary directory receives any native checks."""
    from ae_host import prepared,clone_ae,native
    from lifecycle import verified
    from followup import workspace
    root,j,folder,doc=prepared(root,ver,False)
    delivered=read(folder/'state.json')['stage']=='delivered'
    seal=verified(root,j,ver)['key'] if delivered else None
    if extra is not None:
        config=read(extra)
        require(isinstance(config,dict)and config and set(config)<=set(KEYS),'actors 只接受原帧与转向附加规则')
        merge(doc.setdefault('review',{}),config)
    files=read(folder/'inputs.json')
    initial=sha(folder/'AE/Master.aep')
    results=reports_for(doc)
    require(any(r['state']!='not_declared' for r in results.values()),'请声明原帧或朝向约束。旧工程可通过 --rules 只读追加')
    bad=any(r['state']=='fail' for r in results.values())
    proof=None;screen=None
    source=source_receipt(root,j,doc,files) if results['sprites']['state']=='pass'else None
    if pixels:require(results['facing']['state']!='not_declared','对照朝向需要 facing')
    if not bad and (native_test or pixels):
        with tempfile.TemporaryDirectory(prefix='ae-actors-')as temp:
            work=absolute(temp)
            workspace(j,work)
            aep=clone_ae(folder,work)
            if native_test:proof=native(work,aep.parent,doc,j,True)
            if pixels:
                from poses import rendered
                screen=rendered(doc,j,folder,aep,work,delivered)
                bad=screen['state']=='fail'
            require(sha(aep)==initial,'独立副本异常改变')
    prepared(root,ver,False)
    if delivered:require(verified(root,j,ver)['key']==seal,'复测期间封存内容发生变化')
    require(sha(folder/'AE/Master.aep')==initial,'复测期间原工程变化')
    return dict(version=ver,plugin=VERSION,state='fail'if bad else('manual'if screen and screen['state']=='manual'else'pass'),
           aep_sha256=initial,unchanged=True,seal=seal,structural=results,originals=source,native=proof,pixels=screen,
           scope='按实际执行项分别报告。结构检测不代替成片判断，未声明的部分不计为通过。')

def direction_review(report):
    return dict(rule='R14',state='manual' if report.get('state')=='pass'else'fail',
                frames=report.get('review_frames',[]),turns=len(report.get('turns',[])),
                local_only=report.get('local_only',[]),reason='逐项查看转向帧、出画和接管关系，由 Codex 完成')

def turn_queue(report,queue,unlocated):
    """Distinct labels prevent two units turning on the same frame from merging into one case."""
    if report.get('state')not in ('pass','fail'):return
    used=set()
    for t in report.get('turns',[])+report.get('joins',[]):
        f=t['master']
        action={'exit':'退场','enter':'入场','turn':'转身'}[t.get('event','turn')]
        label='R14 · '+t['comp']+' / '+str(t['body'])+' · 第 '+str(t['ae_layer'])+' 层 · '+action+('向左'if t['direction']=='left'else'向右')
        if t['hidden']:label+=' · 透明帧，核独立层'
        if f is not None:
            queue.setdefault(label,[]).append(f)
            used.add(f)
    extra=sorted(set(report.get('review_frames',[]))-used)
    if extra:queue['R14 · 入场或退场接管']=extra
    for cid,body,f in report.get('local_only',[]):
        unlocated.append(f'R14 · {cid} / {body} · 本地第 {f} 帧，单独查看预合成')

