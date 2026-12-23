"""R15–R17. Hold state at launch, follow the actual shot, distinguish complete and staged linkage."""
from collections import Counter
from math import dist
from core import Problem,require,name
from coordinates import Space,route,present,index_in
from timeline import numeric,keyed,vec
from armory import inspect,only,path_mark,window,source
from ballistics import curve

def _unique(seen,key,note):
    require(key not in seen,note+' 标识重复或两个事件共用了同一图层')
    seen.add(key)

def _onset(space,path,f,label):
    require(space.live(path,f) and not space.live(path,f-1),label+' 首帧错位 F'+str(f))

def _close(p,q,tol,note):
    delta=dist(p,q)
    require(delta<=tol,f'{note} 偏差 {delta:.3f} px，容差 {tol} px')
    return delta

def linked_hit(space,r,ref,shot,fire,binding,spec,wid,tol,speed,note):
    from rules import hit
    c=space.cs[r['comp']]
    pref=route(ref)[:-1]
    require(space.identity(ref)==space.identity(space.prefix(c['id'],r.get('placement'))+(r['shot'],)),note+' 命中来自别的预合成实例')
    at=r['start'];end=r['end']
    window(fire,at,space.n,note)
    target=pref+(r['target'],);fx=pref+(r['effect'],)
    eff=space.ref(fx)[2]
    require(len({space.identity(p)for p in (target,fx,ref)})==3,note+' 目标、受击和弹道必须是独立图层')
    require(space.ref(target)[2]['kind']!='null' and shot.get('target')==eff.get('target')==r['target']==binding['hit'],
            note+' 弹道、效果和实际目标没有同一编号')
    require(shot['f']==fire and shot['t']in (at,at+1) and eff['f']==at and eff['t']==end,note+' 接触时间不一致')
    require(all(space.time(ref,f)==f for f in range(fire,end)),note+' 联动路径应使用相同帧时钟')
    require(keyed(shot['p']) and shot['p'][0][0]==fire and shot['p'][-1][0]==at,note+' 弹道首尾关键帧不完整')
    require(0<=r['tolerance_px']<=tol+1e-6,note+' 命中容差大于联动容差')
    visual=r.get('visual',{})
    samples=visual.get('frames',list(range(at,min(at+3,end))))
    require(isinstance(samples,list)and all(type(t)is int and at<=t<end for t in samples) and len(set(samples))==len(samples),
            note+' 命中帧只可在实际跟随区间取样')
    radius=visual.get('radius',64);limit=visual.get('tolerance_px',max(3.5,r['tolerance_px']))
    require(numeric(radius)and radius>=8 and numeric(limit)and 0<limit<radius,
            note+' 实渲容差和取样半径无效')
    if 'points'in visual:
        points=visual['points']
        require(isinstance(points,list) and all(vec(p,3)and type(p[0])is int for p in points)
                and sorted(p[0]for p in points)==sorted(samples),note+' 主片命中坐标必须逐个覆盖采样帧')
        for f,x,y in points:
            _close([x,y],space.position(target,f,r.get('offset',[0,0])),tol,note+' 命中坐标与实际目标不一致 F'+str(f))
    if 'volley'in shot and 'volley'in eff:
        require(eff['volley']==shot['volley'],note+' 受击关联到另一组发射')
    source(eff,spec.get('impact','$shape'),wid,note+' 受击图案')
    _onset(space,fx,at,note+' 受击')
    require(all(space.live(ref,f) for f in range(fire,at)),note+' 飞行途中断帧')
    entry=hit(space.doc,r,c)
    endpt=space.position(target,at,r.get('offset',[0,0]))
    terminal=space.position(ref,at,allow_last=True)
    _close(terminal,endpt,tol,note+' 主片落点')
    offsets=[]
    for t in range(at,end):
        aim=space.position(target,t,r.get('offset',[0,0]))
        offsets.append(_close(space.position(fx,t),aim,tol,note+' 光效脱离目标 F'+str(t)))
    # Motion is measured in the battle space. Camera shake must not be counted as projectile speed.
    pts=[space.position(ref,f,allow_last=f==at,stop=len(pref)) for f in range(fire,at+1)]
    require(dist(pts[0],pts[-1])>.01,note+' 弹道没有位移')
    if 'arc'in binding:
        path=curve(pts[0],pts[-1],fire,at,binding['arc'])
        for actual,wanted in zip(pts,path):_close(actual,wanted[1:],tol,note+' 弹道中途偏离 F'+str(wanted[0]))
    steps=[dist(x,y)for x,y in zip(pts,pts[1:])]
    if speed is not None:require(max(steps)<=speed,note+' 单帧飞行位移超限')
    return dict(target=r['target'],arrival=at,until=end,peak_step_px=round(max(steps),4),
                error_px=round(max(offsets+[entry['max_error_px'],dist(terminal,endpt)]),5),
                refs=[path_mark(space,target,'目标',at),path_mark(space,fx,'受击',at)])

def flight(space,cfg,launch):
    mode=cfg.get('mode','linked');linked=mode=='linked'
    tol=cfg.get('tolerance_px',1);speed=cfg.get('max_step_px')
    require(numeric(tol)and 0<tol<=8 and (speed is None or (numeric(speed)and speed>0)),'联动容差或单帧速度无效')
    schedule=set();groups=set();used=set();seen_layers=set();strikes={};taken=set()
    proofs=[];events=[];shots=0;hits=0;misses=0;cross=0;burst_width=0;stills=[];core_samples=0
    for r in space.doc.get('checks',[]):
        if r['type']!='hit':continue
        c=space.cs[r['comp']]
        key=(r['comp'],index_in(c,r['shot']))
        require(key not in strikes,'一条弹道不能重复冒充多个独立命中')
        strikes[key]=r
    tracks={t['id']:t for t in cfg['tracks']}
    volleys=cfg['volleys']
    require(isinstance(volleys,list)and volleys,'没有发射清单')
    for row in volleys:
        only(row,'id track at weapon shots generated','发射')
        bid=name(row['id']);who=row['track'];f=row['at'];note=who+' / '+bid+' F'+str(f)
        _unique(groups,bid,note);_unique(schedule,(who,f),note)
        require(type(f)is int and (who,f)in launch,note+' 额外射击或发射时间不符')
        stage=launch[who,f];wid=stage['weapon'];spec=cfg['weapons'][wid]
        require(row['weapon']==wid,note+' 弹药不是发射时的武器')
        require(isinstance(row['shots'],list)and len(row['shots'])==len(spec['muzzles']),note+' 齐射枪口数不符')
        event=dict(id=bid,track=who,frame=f,weapon=wid,mode=mode,
                   refs=[path_mark(space,tracks[who]['actor'],'射手',f),path_mark(space,stage['held'],'持枪',f)],shots=[])
        for slot,(bolt,socket)in enumerate(zip(row['shots'],spec['muzzles'])):
            only(bolt,'path flash hit miss until arc'if linked else 'path until observed gaps',note+' 弹道')
            ref=route(bolt['path']);cid,num,shot=space.ref(ref)
            _unique(used,space.identity(ref),note)
            seen_layers.add((cid,num));shots+=1
            source(shot,spec['projectile'],wid,note+' 弹药')
            _onset(space,ref,f,note+' 弹道')
            if linked:require(shot.get('volley',bid)==bid and shot.get('weapon',wid)==wid,note+' 弹道串组')
            slot_start=len(event['refs'])
            event['refs'].append(path_mark(space,ref,'弹道 '+str(slot+1),f))
            start=space.position(ref,f)
            state=dict(muzzle=slot+1,projectile=shot.get('id',shot['name']),origin=start)
            if spec.get('cores'):
                atoms=spec['cores'];sub=space.cs[shot['src']]
                require(len({index_in(sub,k)for k in atoms})==len(atoms),note+' 同一弹芯被重复统计')
                state['cores']=len(atoms)
            burst_width+=state.get('cores',1)
            if not linked:
                until=bolt['until']
                end=window(f,until,space.n,note)
                hidden=set()
                for left,right,why in bolt.get('gaps',[]):
                    span=window(left,right,space.n,note)
                    require(f<left<right<=until and isinstance(why,str)and why.strip()and not hidden.intersection(span),
                            note+' 遮挡区间或说明错误')
                    hidden.update(span)
                require(all(space.live(ref,t)==(t not in hidden)for t in end)and not space.live(ref,until)
                        and shot['f']==space.time(ref,f)and shot['t']==space.time(ref,until-1)+1,note+' 分段弹道显隐错位')
                if hidden:state['gaps']=bolt['gaps']
                visible=[t for t in end if t not in hidden]
                require(vec(bolt['observed'],2),note+' 分段弹道缺少起点基准')
                state['sample_error_px']=round(_close(start,bolt['observed'],tol,note+' 分段起点'),5)
                if len(visible)==1:
                    stills.append(dict(id=bid,frame=f,reason='仅见一帧，无法实测飞行位移'))
                    state['motion']='unmeasured'
                else:
                    require(keyed(shot['p'])and any(dist(start,space.position(ref,t))>.01 for t in visible),
                            note+' 分段弹道无位移')
                state['until']=until
            else:
                origin=space.position(stage['held'],f,socket)
                state['muzzle_error_px']=round(_close(start,origin,tol,note+' 离开枪口'),5)
                flame=route(bolt['flash']);fc,fi,glow=space.ref(flame)
                _unique(used,space.identity(flame),note+' 枪口焰');seen_layers.add((fc,fi))
                source(glow,spec.get('flash','$shape'),wid,note+' 枪焰')
                require(glow.get('volley',bid)==bid,note+' 枪口焰串组')
                _onset(space,flame,f,note+' 枪焰')
                width=spec.get('flash_frames',1)
                window(f,f+width,space.n,note)
                for t in range(f,f+width):
                    _close(space.position(flame,t),space.position(stage['held'],t,socket),tol,note+' 枪焰错位')
                require(not space.live(flame,f+width),note+' 枪焰残留')
                event['refs'].append(path_mark(space,flame,'枪焰 '+str(slot+1),f))
                proofs.append(dict(rule='R16-'+bid+'-'+str(slot+1)+'-muzzle',frame=f,signal=origin,hide=[(fc,fi)],radius=9))
                require(('hit'in bolt)!=('miss'in bolt),note+' 必须声明击中或明确的未命中原因')
                if 'hit'in bolt:
                    key=(cid,num)
                    require(key in strikes,note+' 找不到这次射击对应的命中检查')
                    _unique(taken,key,note+' 命中')
                    r=strikes[key]
                    try:info=linked_hit(space,r,ref,shot,f,bolt,spec,wid,tol,speed,note)
                    except (ValueError,TypeError,KeyError,IndexError)as exc:
                        raise Problem('R17 '+note+' '+str(exc))from exc
                    prefix=ref[:-1];fxc,fxi,_=space.ref(prefix+(r['effect'],))
                    _unique(used,space.identity(prefix+(r['effect'],)),note+' 受击层')
                    seen_layers.add((fxc,fxi))
                    event['refs'].extend(info.pop('refs'))
                    state.update(info);last=info['arrival'];hits+=1
                    require(set(range(last,min(last+2,r['end'])))<=set(r.get('visual',{}).get('frames',range(last,r['end']))),
                            'R17 '+note+' 漏测首个或次个命中帧')
                else:
                    require((cid,num) not in strikes and isinstance(bolt['miss'],str)and bolt['miss'].strip() and
                            not shot.get('target'),note+' 脱靶仍有命中或缺少原因')
                    last=bolt['until'];span=window(f,last,space.n,note)
                    require(all(space.live(ref,t)for t in span)and not space.live(ref,last),note+' 脱靶时段错误')
                    require(last-f>=2 and dist(start,space.position(ref,last-1))>.01,note+' 未命中弹道未飞出')
                    state.update(miss=bolt['miss'],until=last);misses+=1
                t=f+(last-f)//2
                proofs.append(dict(rule='R16-'+bid+'-'+str(slot+1)+'-beam',frame=t,
                                   signal=space.position(ref,t),hide=[(cid,num)],radius=9))
            next_switch=next((st['at']for st in tracks[who]['states']if st['at']>f),None)
            out=state.get('until') if 'arrival'not in state else state['arrival']
            if spec.get('cores'):
                # A bright counter can merge with a beam in the film. Count the identified core
                # layers at every active instant, including the segment immediately before contact.
                times=visible if not linked else range(f,last+int(shot['t']>last and 'arrival'in state))
                for moment in times:
                    pts=[space.position(ref+(k,),moment)for k in atoms]
                    require(len({tuple(p)for p in pts})==len(pts),note+' 多道弹芯重叠 F'+str(moment))
                    core_samples+=len(pts)
            if next_switch is not None and (out>=next_switch if 'arrival'in state else out>next_switch):cross+=1
            if linked:state['refs']=event['refs'][:2]+event['refs'][slot_start:]
            event['shots'].append(state)
        events.append(event)
    require(schedule==set(launch),'缺少应发射的弹组 '+str(sorted(set(launch)-schedule)[:6]))
    if linked:require(taken==set(strikes),'有命中没有对应的发射事件')
    for who,track in tracks.items():
        if 'pool'not in track:continue
        pool=track['pool'];only(pool,'space prefix','弹组覆盖')
        require(isinstance(pool['prefix'],str)and pool['prefix'].strip(),who+' 弹组池缺少前缀')
        path=route(pool['space'],True)
        cid=space.ref(path)[2]['src'] if path else space.main
        expected={space.identity(path+(i,))for i,l in enumerate(space.cs[cid]['layers'])
                  if l.get('id','').startswith(pool['prefix'])}
        actual={space.identity(b['path'])for r in volleys if r['track']==who for b in r['shots']}
        require(expected==actual,who+' 弹组池存在漏检、错列或孤立弹道')
    for cid,c in space.cs.items():
        for i,l in enumerate(c['layers']):
            if l.get('combat_role')in ('shot','impact','flash'):
                require((cid,i)in seen_layers,cid+' 有游离的战斗层 '+l['name'])
    return dict(mode=mode,volleys=len(events),projectiles=shots,cores=burst_width,core_samples=core_samples,
                hits=hits,misses=misses,carried_over=cross,events=events,single_frame=stills),proofs

def readout_signals(space,items):
    """Test separated glyph regions. A readable digit cannot compensate for a hidden sign."""
    out=[]
    w=space.cs[space.main]['w'];h=space.cs[space.main]['h']
    for item in items:
        cid=item['comp'];c=space.cs[cid]
        for i,rec in enumerate(item.get('readability',[])):
            only(rec,'frame layer parts contrast min_luma','读数区域')
            f=rec['frame'];key=rec['layer'];parts=rec['parts']
            require(type(f)is int and 0<=f<space.n and isinstance(parts,list)and parts,'字符区域或帧号无效')
            require(any(row[1]==key for row in item['values']),'可读性采样未绑定该计数器的文字层')
            n=index_in(c,key)
            routes=[space.prefix(cid,pr)for pr in item['paths']]if 'paths'in item else [space.prefix(cid)]
            require(sum(space.live(pr+(key,),f)for pr in routes)==1,'采样时刻读数已消失或多次重叠 F'+str(f))
            for part in parts:
                require(len(part)==5 and all(type(x)is int for x in part),'独立字符区需提供 x y w h 和像素数')
                x,y,a,b,count=part
                require(a>=3 and b>=3 and 0<=x<=w-a and 0<=y<=h-b and 0<count<=a*b,'字符采样区越界或门槛异常')
            contrast=rec.get('contrast',32);luma=rec.get('min_luma',0)
            require(type(contrast)is int and type(luma)is int and 0<contrast<=255 and 0<=luma<=255,'对比或亮度门槛无效')
            out.append(dict(frame=f,rule='R15-read-'+item['id']+'-'+str(i+1),hide=[(cid,n)],parts=parts,
                            contrast=contrast,min_luma=luma))
    return out

def examine(doc,space=None):
    cfg=doc.get('review',{}).get('combat')
    if 'combat'not in doc.get('review',{}):return dict(state='not_declared',rules=['R15','R16','R17']),[]
    result={'state':'fail','rules':['R15','R16','R17']};code='R15'
    try:
        # A malformed slot can orphan the expected gun. Identify it before the full tree check.
        space=space or Space(doc,draft=True)
        if isinstance(cfg,dict)and 'tolerance_px'in cfg:
            code='R16'
            require(numeric(cfg['tolerance_px'])and 0<cfg['tolerance_px']<=8,'联动容差无效')
            code='R15'
        data,launch=inspect(space,cfg);result['loadout']=data
        text_checks=readout_signals(space,cfg.get('counters',[]))
        data['readability_samples']=len(text_checks)
        code='R16'
        link,proofs=flight(space,cfg,launch)
        proofs.extend(text_checks)
        result['fire']=link
        complete=link['mode']=='linked'
        result.update(state='pass'if complete else 'partial',continuous=complete,
                      hit_coverage='linked' if complete else 'segments_only')
        if not complete:result['limit']='只核实装备、分段发射与独立命中，无法证明每条弹道从枪口连续飞抵同一目标。'
        if complete:
            for track in cfg['tracks']:
                for i,stage in enumerate(track['states']):
                    if 'counter'in stage.get('cause',{}):
                        cue=stage['cause'];item=next(c for c in cfg['counters'] if c['id']==cue['counter'])
                        info=next(c for c in data['counters']if c['id']==cue['counter'])
                        for name0,f in [('icon',info['broken']-1),('drop',info['drop']),('drop',stage['at']-1)]:
                            path=route(cue['path'])+(item[name0],);cc,idx,_=space.ref(path)
                            signal=dict(rule='R15-'+track['id']+'-'+str(i+1)+'-'+name0,frame=f,
                                        hide=[(cc,idx)],signal=space.position(path,f),radius=20)
                            if signal not in proofs:proofs.append(signal)
                    held=stage['held'];cid,idx,_=space.ref(held)
                    last=track['states'][i+1]['at']-1 if i+1<len(track['states'])else track['end']-1
                    for f in sorted({stage['at'],last}):
                        proofs.append(dict(rule='R15-'+track['id']+'-'+str(i+1),frame=f,hide=[(cid,idx)],
                                           signal=space.position(held,f),radius=20))
        return result,proofs
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,StopIteration,OverflowError)as ex:
        result.update(failed='R17' if str(ex).startswith('R17 ')else code,error=str(ex)or type(ex).__name__)
        return result,[]
