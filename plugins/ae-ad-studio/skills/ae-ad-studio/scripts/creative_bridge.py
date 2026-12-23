"""Project adapter for local MCP storyboards and protected, editable AE openings."""
from core import *
from timeline import normalize,structural,media_check
from ae_host import invoke,host
from fractions import Fraction
import copy, re, json, argparse

def shot_frame(t,ratio):
    x=Fraction(str(t))*Fraction(ratio)
    require(x>=0,'时间不能为负数')
    return int(x+Fraction(1,2))

def board_to_layers(board,rate,width,height,shift=0,limit=None):
    """Make editable title layers, time markers and deliberately empty visual slots. No fake shots."""
    shots=board['shots'];slots=[];titles=[];markers=[]
    require(shots and isinstance(shift,int) and shift>=0,'空分镜或起点错误')
    previous=shift;seen=set()
    for s in shots:
        fr=shift+shot_frame(s['start'],rate);to=shift+shot_frame(s['end'],rate)
        no=s['no'];require(isinstance(no,int) and no>0 and no not in seen,'镜头编号错误');seen.add(no)
        require(previous==fr and to>fr and (limit is None or to<=limit),'分镜有断层、重叠或越界')
        previous=to;key='shot_%03d'%no
        slots.append(dict(kind='null',name='分镜位 %02d'%no,id=key,f=fr,t=to,comment=s['visual'][:180]))
        markers.append([fr,'镜 %02d '%no+s['visual'][:82]])
        if s.get('caption','').strip():
            titles.append(dict(id=key+'_caption',name='分镜字幕 %02d'%no,text=s['caption'].strip(),font_size=round(width*.053),p=[width/2,round(height*.80)],f=fr,t=to,stroke='#231622',stroke_width=5))
    return dict(layers=slots,marks=markers,hud=titles)

def checked_plan(board,install):
    require(board['schema']=='ae-ad-studio/openings-1','创意计划格式错误')
    n=board['frames'];stop=board['change'][1]
    require(type(stop)is int and type(n)is int and type(board.get('join_frame',stop))is int and 0<board.get('join_frame',stop)<=stop,'原帧接回点无效')
    require(0<stop<n and board['change']==[0,stop]and board['protect']==[stop,n]and board['original_audio'] is True,'保护段错误')
    require(board['rate']==install['rate']and n==install['frames'],'与指定片源不符')
    codes=set()
    for v in board['variants']:
        require(re.fullmatch(r'[A-Za-z0-9_-]{1,40}',v['code'])and v['code'] not in codes,'版本编号不合法或重复');codes.add(v['code'])
        previous=0
        require(len(v['shots'])==len(v['storyboard']['shots'])>0,'镜头数')
        for s,t in zip(v['shots'],v['storyboard']['shots']):
            require(type(s['f'])is int and type(s['t'])is int and s['f']==previous and s['f']<s['t']<=stop,'开头镜头出入点错误')
            require([s['f'],s['t']]==[shot_frame(t[k],board['rate'])for k in ('start','end')],'秒帧转换不一致')
            require(s['caption']==t['caption'] and s['visual']==t['visual'],'字幕或画面描述不一致')
            if s['source_frame'] is not None:require(type(s['source_frame'])is int and 0<=s['source_frame']<n,'取材帧越界')
            previous=s['t']
        require(previous==stop,'开头时长错误')
    require(len(codes)>0,'没有版本')
    require(all(v['shots'][-1]['f']<=board.get('join_frame',stop)for v in board['variants']),'回接点在演出结束之前')
    return stop

def join(spec,plan,base,j):
    """Wrap the original MASTER without rewriting its layers or its original time base."""
    stop=checked_plan(plan,j)
    rootid=base['master'];n=j['frames'];w,h=j['width'],j['height']
    require(j['rate']==base['rate']and j['id']==base['project'],'源工程不匹配')
    flags=set(c['id'] for c in base['comps'])
    audio=[a['id']for a in base['assets']if a['path'].lower().endswith('.wav')]
    if j.get('source_audio'):require(len(audio)==1,'需要原片的单一混音轨')
    sound=audio[0] if audio else None
    comps=copy.deepcopy(spec['comps']);lookup={c['id']:c for c in comps}
    require(len(lookup)==len(comps)and not flags.intersection(lookup),'扩展合成编号冲突')
    require(set(spec['outputs'])=={v['code']for v in plan['variants']},'创意版本数不符')
    reel=[];marks=[];entries=[]
    heads=[d['head'] for d in spec['outputs'].values()]
    titles=[d['name'] for d in spec['outputs'].values()]
    require(len(set(heads))==len(heads) and len(set(titles))==len(titles),'每版应有独立开头与输出名')
    require(not set(titles).intersection(c['name'] for c in base['comps']+comps),'输出与现有合成重名')
    resume=plan.get('join_frame',stop)
    for i,v in enumerate(plan['variants']):
        oc=spec['outputs'][v['code']];head=lookup[oc['head']]
        require(head['n']==stop and (head.get('w',w),head.get('h',h))==(w,h),'开头长度或画幅错误')
        head['marks']=[[s['f'],s['kind']+' · '+s['visual'][:46]] for s in v['shots']]
        k=oc['head'];key='film_'+v['code']
        require(k in lookup and not any(z['id']==key for z in comps),'缺镜头或重复编号')
        # One continuous audio stem and two visual spans. The source time of the common body stays at zero.
        links=[dict(src=rootid,name='02 ｜ 共用正文 · 保持源时间',start=0,f=stop,t=n,mute=True,label=10),
               dict(src=k,name='01 ｜ 独立开头 · 双击编辑',f=0,t=stop,mute=True,label=oc['label'])]
        if sound:links.append(dict(src=sound,name='原声 ｜ 整轨连续',f=0,t=n,label=14))
        comps.append(dict(id=key,name=oc['name'],layers=links,folder='root',label=oc['label'],n=n,marks=[[0,v['name']],[stop,'保护段 ｜ 原片从同一帧接回']]))
        entries.append(key)
        reel.append(dict(src=key,name=oc['name'],f=i*stop,t=(i+1)*stop,start=i*stop))
        marks.append([i*stop,oc['name']])
    comps.append(dict(id='hooks_07',name='00_三个开头连看' if len(reel)==3 else '00_开头连看',n=len(reel)*stop,folder='root',label=13,layers=reel,marks=marks))
    folders={'root':'00_开头制作','x':'07_参考控制',**spec['folders']}
    # Normalize new data only. All inherited asset, expression and rig records stay unchanged.
    addon=normalize(None,dict(j,source_audio=None),{'comps':comps,'folders':folders,'master':'hooks_07'},'V070')
    if resume<stop:
        # When reconnecting early the visible part of each intro must be the unmodified source.
        allowed={'kind','name','src','f','t','start','mute','p','s','o','r','label','curve','comment','id','locked'}
        for c in addon['comps']:
            if c['id']not in heads:continue
            tail=[l for l in c['layers'] if l['t']>resume]
            require(len(tail)==1,'接回区间不允许叠加其他图层')
            l=tail[0]
            require(set(l)<=allowed and l.get('src')==rootid and l['f']==resume and l['t']==stop and l['start']==0 and l.get('mute')is True and l['p']==[w/2,h/2] and l['s']==[100,100]and l['o']==100 and l['r']==0,'提前接回必须等速、原位和静音')
    # Validate the whole directed graph from a virtual root with the reel length.
    merged=copy.deepcopy(base);merged['folders'].update(folders)
    for c in merged['comps']:
        if c['id']==rootid:c['name']='原版主合成'
    merged['comps']+=copy.deepcopy(addon['comps']);merged['comps'][-1]['name']='MASTER';merged['master']='hooks_07'
    metrics=structural(merged,dict(j,frames=len(reel)*stop,source_audio=None))
    for c in addon['comps']:
        for l in c['layers']:
            if c['id'] in entries:
                if l.get('src')==rootid:require(l['start']==0 and l['f']==stop and l['t']==n,'正文错位')
                elif l.get('src')==sound and sound:require(l['start']==0 and l['t']==n,'原声错位')
                else:require(l['t']<=stop,'开头溢出')
    return dict(comps=addon['comps'],folders=folders,first=entries[0],sound=sound,summary=metrics,cut=stop)

def assemble(baseline,planpath,specpath,dest,work):
    baseline=absolute(baseline);dest=absolute(dest);work=absolute(work)
    original=baseline/'Master.aep'
    require(original.is_file() and original!=dest and not dest.exists() and dest.suffix.lower()=='.aep','输出必须是新 AEP')
    require(baseline.resolve() not in dest.resolve().parents and baseline.resolve() not in work.resolve().parents and work.resolve()!=baseline.resolve(),'只允许在独立副本上工作')
    require(work.resolve() not in dest.resolve().parents and dest.parent.resolve() not in work.resolve().parents,'工作目录必须与交付目录分开')
    require(not work.exists(),'工作目录已存在')
    base=read(baseline/'source.json');j=read(baseline/'project.json')
    plan=read(planpath);spec=read(specpath)
    require(spec['original_sha256']==sha(original),'基准 AEP 已变化')
    require(spec['plan_sha256']==sha(Path(planpath)),'分镜变化，需重新绑定')
    require(spec.get('schema')=='ae-ad-studio/variant-art-1','开头图层计划格式错误')
    from preflight import inspect_intro
    result,bounds=inspect_intro(spec,plan,base,j)
    require(bounds['ok'],'开头文字需复核，运行 fit-text '+str(bounds['issues'][:4]))
    dest.parent.mkdir(exist_ok=True,parents=True)
    folder=dest.parent/'Media'
    if not folder.exists():shutil.copytree(baseline/'Media',folder)
    files=media_check(base,folder)
    require(files==media_check(base,baseline/'Media'),'原始素材与交付目录不一致')
    work.mkdir(exist_ok=False,parents=True)
    payload=dict(base=dest.parent.as_posix(),fps=rate(j['rate']),output=dest.as_posix(),fromCopy=original.as_posix(),
        files={i['id']:i['path']for i in base['assets']},nfiles=len(base['assets']),
        original=[[c['id'],len(c['layers']),c['name'],c['n']]for c in base['comps']],**result)
    engine=(HOME/'templates/engine.jsx').read_text(encoding='utf-8-sig')
    helpers=engine[engine.index('    var dir='):engine.index('    function build()')]
    jsx=(HOME/'templates/variants.jsx').read_text(encoding='utf-8-sig')
    script=work/'apply.jsx'
    script.write_text(jsx.replace('/*LIBRARY*/',helpers).replace('/*DATA*/',json.dumps(payload,ensure_ascii=True,separators=(',',':'),allow_nan=False)),encoding='utf-8-sig')
    code=invoke([host()/'AfterFX.com','-m','-r',script],work,timeout=900)
    errs=[p.name for p in work.glob('ERROR*')]
    require(not errs and code==0 and dest.exists() and (work/'proof.aep').is_file(),'AE 复开失败 '+repr([code,errs]))
    mark=re.search(rb'STUDIO07_C(\d+)_L(\d+)_F(\d+)_T(\d+)_S(\d+)_K(\d+)_EDIT(\d)(\d)_STUDIO07_DONE',(work/'proof.aep').read_bytes())
    require(mark,'无改稿回执')
    receipt=dict(zip('comps layers files new_text new_shape new_transform_keys text_edit position_edit'.split(),map(int,mark.groups())))
    require(receipt['comps']==result['summary']['comps'] and receipt['layers']==result['summary']['layers'] and receipt['files']==len(files),'复开结构不符')
    require(sha(original)==spec['original_sha256'] and media_check(base,folder)==files==media_check(base,baseline/'Media'),'基准或交付文件变更')
    record=dict(text_layout=bounds,version=VERSION,base=spec['original_sha256'],plan=sha(Path(planpath)),spec=sha(Path(specpath)),aep=sha(dest),native=receipt,metrics=result['summary'],assets=files)
    dump(work/'audit.json',record)
    return record

if __name__=='__main__':
    cli=argparse.ArgumentParser(description='Bridge creative MCP and native AE projects')
    actions=cli.add_subparsers(dest='cmd',required=True)
    ab=actions.add_parser('build')
    for x in ('baseline','plan','spec','aep','work'):ab.add_argument('--'+x,type=Path,required=True)
    fit=actions.add_parser('fit-text')
    for x in ('baseline','plan','spec','output'):fit.add_argument('--'+x,type=Path,required=True)
    sb=actions.add_parser('map')
    for x in ('board','project','output'):sb.add_argument('--'+x,type=Path,required=True)
    args=cli.parse_args()
    if args.cmd=='fit-text':
        from preflight import inspect_intro
        spec=read(args.spec)
        require(spec['original_sha256']==sha(args.baseline/'Master.aep') and spec['plan_sha256']==sha(args.plan),'输入已改变')
        _,report=inspect_intro(spec,read(args.plan),read(args.baseline/'source.json'),read(args.baseline/'project.json'),fix=True)
        print(pack(report))
        if not report['ok']:raise SystemExit(2)
        dump(args.output,spec,new=True)
    elif args.cmd=='map':
        j=read(args.project)
        dump(args.output,board_to_layers(read(args.board),j['rate'],j['width'],j['height'],limit=j['frames']),new=True)
    else:print(json.dumps(assemble(args.baseline,args.plan,args.spec,args.aep,args.work)['native'],ensure_ascii=False))
