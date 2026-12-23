"""Weapon state, in-flight locking, staged perspective motion, and local or pinned impacts."""
from math import dist
from core import require
from timeline import vec,attachment
from armory import only
from coordinates import property_at
from live import js

FD='thisComp.frameDuration'
def sec(f):return '('+js(f)+'*'+FD+')'
def vector(v,what):
    require(vec(v,2),what+' 须为二维偏移')
    return v

def shared(w,paths):
    entries=[w.scene.chain(r)for r in paths]
    prefix=0
    for seq in zip(*[row[:-1]for row in entries]):
        if len({s[:2]for s in seq})!=1:break
        prefix+=1
    return prefix

def keypos(w,path,f,offset,stop):
    # Measure the saved, unmodified layout even when a weapon's new visibility range is longer.
    result=list(offset)
    chain=w.scene.chain(path)
    for at in range(len(chain)-1,stop-1,-1):
        cid,_,l=chain[at]
        if at<len(chain)-1:
            c=w.cs[l['src']];a=l.get('a',[c['w']*.5,c['h']*.5])
            result=[result[0]-a[0],result[1]-a[1]]
        result=attachment(l,f,result,w.cs[cid])
    return result

def point(w,owner,path,t,offset,stop=0):
    """An anchor-relative local point through actual AE placement transforms and source clocks."""
    tail=w.scene.chain(path)[stop:]
    require(tail,'联动路径为空')
    q=t;stack=[]
    for cid,i,l in tail:
        inst=w.reference(owner,(cid,i))
        stack.append((inst,q))
        if (cid,i)!=tail[-1][:2]:
            q=inst+'.sourceTime('+q+')'
    at,q=stack.pop()
    offset=js(offset) if not isinstance(offset,str) else offset
    local=at+'.anchorPoint.valueAtTime('+q+')'
    result=at+'.toComp('+local+'+'+offset+','+q+')'
    while stack:
        host,parentT=stack.pop()
        result=host+'.toComp('+result+','+parentT+')'
    return result

def delta(w,owner,path,at,offset,depth,origin=None):
    return '('+point(w,owner,path,sec(at),offset,depth)+'-'+js(origin if origin is not None else keypos(w,path,at,offset,depth))+')'

def local_delta(w,k,path,d,depth):
    """Undo enclosing precomp placement and parent transforms for a scene-space displacement."""
    for cid,i,l in w.scene.chain(path)[depth:-1]:
        d=w.reference(k,(cid,i))+'.fromCompVec('+d+',time)'
    if 'parent'in w.row(k):d='parent.fromCompVec('+d+',time)'
    return d

def clock(w,paths):
    for path in paths:
        for cid,i,l in w.scene.chain(path)[:-1]:
            require(l['start']==0 and not l.get('remap'),'联动主时钟须 1:1，错时或变速请使用同步转接层 '+cid+' / '+l['name'])

def attached(w,actor,weapon):
    """The socket must actually move with this actor placement, even across a precomp."""
    owner=w.scene.identity(actor)
    chain=w.scene.chain(weapon)
    if len(chain)<len(owner) or w.scene.identity(weapon)[:len(owner)-1]!=owner[:-1]:
        return False
    cid,idx,l=chain[len(owner)-1]
    seen=set()
    while idx!=owner[-1]:
        if 'parent'not in l or idx in seen:return False
        seen.add(idx)
        idx=l['parent'];l=w.row((cid,idx))
    return True

def install_switch(w,track):
    states=track['states'];held=[w.path(s['held']) for s in states]
    require(len(set(held))==len(held),'多次换回同款时请各用一个持枪区间')
    clock(w,[track['actor']]+[s['held']for s in states])
    require(all(attached(w,track['actor'],s['held'])for s in states),'持枪层须绑定在对应角色层上，或放在该角色预合成内')
    ctrl=held[0]
    if len(states)>1:
        w.control(ctrl,'武器档位','slider',[[s['at'],i+1]for i,s in enumerate(states)],True)
        for i,k in enumerate(held):
            l=w.row(k)
            w.extend(k,track['start'],track['end'])
            if w.data(k).get('trim') and l.get('src') in w.cs:
                require(not l.get('remap'),'持枪源有变速，请把变速放到内层')
                length=w.cs[l['src']]['n']
                w.expr(k,'tm','持枪取帧','clamp(time-startTime,0,'+sec(length-1)+');')
            exp=choose(w,k,track,'time')
            w.expr(k,'o','换装显隐',exp+'=='+str(i)+' ? value : 0;')
        w.trial('gun',ctrl,ctrl,ctrl,states[0]['at'])
        w.stats['switch_tracks']+=1
    return ctrl

def choose(w,k,track,at):
    n=len(track['states'])
    if n==1:return '0'
    ctrl=w.reference(k,w.path(track['states'][0]['held']))
    return '(clamp(Math.round('+ctrl+'.effect("武器档位")(1).valueAtTime('+at+')),1,'+str(n)+')-1)'

def opts_by_slot(cfg,track,slot=0,sockets=None):
    result=[]
    for st in track['states']:
        wid=st['weapon'];design=cfg['weapons'][wid]
        muzzles=design['muzzles']
        off=muzzles[min(len(muzzles)-1,slot)]
        if sockets is not None:off=sockets.get(wid,off)
        result.append((st['held'],vector(off,'枪口')))
    return result

def muzzle(w,k,track,choices,at,depth,locked=None):
    rows=[point(w,k,path,at,bias,depth) for path,bias in choices]
    if len(rows)==1:return rows[0]
    select=choose(w,k,track,locked or at)
    # AE evaluates both branches of an array literal, so use a lazy conditional for heavy toComp calls.
    value=rows[-1]
    for i in range(len(rows)-2,-1,-1):
        value='(gun=='+str(i)+' ? '+rows[i]+' : '+value+')'
    return '(function(gun){return '+value+';})('+select+')'

def weapon_bank(w,cfg,track,path,at):
    """Pack existing precomps into non-overlapping frame ranges, preserving their own keyframes."""
    k=w.path(path);layer=w.row(k);states=track['states']
    if len(states)<2:return
    choices=tuple(cfg['weapons'][s['weapon']]['projectile']for s in states)
    if len(set(choices))<2:return
    require(all(key in w.cs for key in choices)and layer.get('src')in choices and not layer.get('remap'),
            '跨档弹型须使用独立预合成，不能混用形状与变速素材')
    if choices not in w.banks:
        src=w.cs[layer['src']]
        bank=dict(id='AS.GUN.'+str(len(w.banks)+1),w=src['w'],h=src['h'],n=0,clips=[])
        for key in choices:
            c=w.cs[key]
            require(c['w']==bank['w']and c['h']==bank['h'],'换弹预合成应共用画幅和锚点')
            bank['clips'].append(dict(src=key,at=bank['n'],n=c['n']))
            bank['n']+=c['n']
        w.banks[choices]=bank
    bank=w.banks[choices]
    require(layer['f']>=layer['start']and all(layer['t']-layer['start']<=row['n']for row in bank['clips']),'换弹源没有覆盖完整飞行区间')
    w.data(k)['bank']=bank['id']
    off=[row['at']for row in bank['clips']]
    code='var gun='+choose(w,k,track,at)+';\nvar offset='+js(off)+';\noffset[gun]*thisComp.frameDuration+(time-startTime);'
    w.expr(k,'tm','发射时锁定弹型',code);w.stats['weapon_banks_used']+=1

def impact(w,rule,sp,options):
    """One target per independently editable hit. FX samples the same target and bias as the projectile."""
    cid=rule['comp'];target=w.key(cid,rule['target']);owner=w.key(cid,rule['shot'])
    fx=w.key(cid,rule['effect']);f=w.row(fx);l=w.row(owner)
    hit=rule['start'];bias=vector(rule.get('offset',[0,0]),'受击')
    require(owner==w.path(sp)and l['t']==hit and f['f']==hit,'弹道、受击、命中必须共享切帧')
    require(fx not in w.linked_impacts,'受击层不可多次绑定')
    w.linked_impacts.add(fx)
    pinned=any(w.key(q['comp'],q['effect'])==fx for q in options.get('ground',[]))
    w.control(owner,'受击对象','layer',len(w.cs[cid]['layers'])-target[1])
    w.control(owner,'命中偏移','point',bias)
    w.control(fx,'定点爆炸','check',int(pinned))
    source=w.reference(fx,owner)
    w.reference(owner,target)
    w.reference(fx,target)
    # The target layer control may be retargeted by the designer. A cleared control falls back to the original.
    fallback=w.reference(owner,target)
    common='var S=@shot;var T=S.effect("受击对象")(1);if(!T)T='+fallback+';\n'
    lookup='T.toComp(T.anchorPoint.valueAtTime(b)+S.effect("命中偏移")(1).valueAtTime(S.outPoint),b)'
    original=attachment(w.row(target),hit,bias,w.cs[cid])
    end=common.replace('@shot','thisLayer')+'var b=outPoint;var B='+lookup+';\n'
    fxCode=common.replace('@shot',source)+'var b=effect("定点爆炸")(1)>0 ? S.outPoint : time;\nvar P='+lookup+';\n'
    anchor=w.row(target).get('a',[0,0])
    if f.get('parent')==target[1]:
        # Preserve authored local recoil or a drawn offset, in addition to the hit point itself.
        originalP=[a+b for a,b in zip(anchor,bias)]
        fxCode+='var local=parent.fromComp(P,time);\nlocal+(value-'+js(originalP)+');'
        w.expr(fx,'s','受击保持正向','parent.scale[0]<0 ? [-value[0],value[1]] : value;')
        if f['r']!=0:w.expr(fx,'r','受击角度','parent.scale[0]<0 ? -value : value;')
    else:
        require('parent'not in f,'受击层需要跟随命中目标，或使用无父级的世界空间')
        fxCode+='P;'
    w.expr(fx,'p','受击跟随或落地锁定',fxCode)
    w.trial('contact',(cid,pinned,'parent'in f),target,owner,hit,fx=fx,parented='parent'in f)
    w.stats['impacts']+=1
    return end,original

def trigger(w,cfg,track):
    for state in track['states']:
        if state.get('boost'):
            path=state['boost']['path'];k=w.path(path);a=track['actor'];depth=shared(w,[path,a])
            clock(w,[a,path])
            # Use the authored fractional offset from the actor's anchor in actor space.
            at=state['boost']['at'];offset=[0,0]
            change=point(w,k,a,'time',offset,depth)+'-'+js(keypos(w,a,at,offset,depth))
            w.expr(k,'p','获得武器跟随角色','var D='+change+';\nvalue+'+local_delta(w,k,path,'D',depth)+';')
            w.stats['boosts']+=1
        cue=state.get('cause',{})
        if 'counter'not in cue:continue
        counter=next(q for q in cfg['counters']if q['id']==cue['counter'])
        if not counter.get('drop'):continue
        drop=list(cue['path'])+[counter['drop']];icon=list(cue['path'])+[counter['icon']]
        held=state['held'];k=w.path(drop);l=w.row(k)
        depth=shared(w,[icon,drop,held]);clock(w,[icon,drop,held])
        a=delta(w,k,icon,w.row(w.path(icon))['t']-1,vector(cue.get('icon_offset',[0,0]),'图标'),depth)
        b=delta(w,k,held,state['at'],vector(cue.get('grip_offset',[0,0]),'手持'),depth)
        code='var A='+a+', B='+b+';\nvar D=linear(time,inPoint,Math.max(inPoint+thisComp.frameDuration,outPoint-thisComp.frameDuration),A,B);\nvalue+'+local_delta(w,k,drop,'D',depth)+';'
        w.expr(k,'p','拾取飞向握点',code)
        w.stats['drops']+=1

def linked(w,cfg,tracks,options):
    byshot={w.key(r['comp'],r['shot']):r for r in w.doc['checks']if r['type']=='hit'}
    for burst in cfg['volleys']:
        track=tracks[burst['track']];at=burst['at']
        for slot,bolt in enumerate(burst['shots']):
            path=bolt['path'];k=w.path(path);l=w.row(k)
            flash=bolt.get('flash')
            require(k in byshot,'实时弹道必须对应单独的命中记录 '+str(path))
            rule=byshot[k];arrive=rule['start']
            depth=len(path)-1;choices=opts_by_slot(cfg,track,slot)
            paths=[path]+[x[0]for x in choices]+([flash]if flash else [])
            clock(w,paths)
            require(shared(w,paths)==depth and 'parent'not in l,'发射者和弹道应共用战场坐标，弹道请设为无父级层')
            end,old=impact(w,rule,path,options)
            require(l['f']==at and arrive>at,'发射与图层时间不一致')
            held,bias=choices[max(i for i,s in enumerate(track['states'])if s['at']<=at)]
            origin=keypos(w,held,at,bias,depth)
            # Preserve hand-keyed easing and arc as an editable residual between the two endpoints.
            a=property_at(l,'p',at);b=property_at(l,'p',arrive)
            require(dist(a,origin)<1.1 and dist(b,old)<1.1,'发射或落点与声明偏离，应先通过命中校验')
            w.control(k,'附加弧高','slider',0)
            code=end+'var a=inPoint,u=clamp((time-a)/(b-a),0,1);\nvar A='+muzzle(w,k,track,choices,'a',depth)+';\n'
            code+='var h=effect("附加弧高")(1);\nvalue+linear(u,0,1,A-'+js(a)+',B-'+js(b)+')+[0,-4*h*u*(1-u)];'
            w.expr(k,'p','开火与命中双端绑定',code)
            weapon_bank(w,cfg,track,path,'inPoint')
            w.trial('fire',(track['id'],w.path(held),slot),w.path(track['actor']),k,at)
            if flash:
                fl=w.path(flash)
                require('parent'not in w.row(fl)and fl[0]==k[0],'枪焰要与弹道共用战场')
                ref=w.reference(fl,k)
                w.expr(fl,'p','枪焰随枪',muzzle(w,fl,track,choices,'time',depth,ref+'.inPoint')+';')
                w.stats['flashes']+=1
            w.stats['volleys']+=1

def staged(w,cfg,tracks,opts):
    """Preserve photographed trajectories while transporting path edits between nested comps."""
    seg=opts['segments']
    only(seg,'muzzles contacts flashes followers','分段轨道')
    shots={r['id']:r for r in cfg['volleys']}
    require(len(shots)==len(cfg['volleys']),'需要唯一齐射 id')
    rules={w.key(r['comp'],r['shot']):r for r in w.doc['checks']if r['type']=='hit'}
    paired={};seen=set();branch_ids=set()
    sockets=seg.get('muzzles',{})
    require(isinstance(sockets,dict)and set(sockets)<=set(cfg['weapons']),'未知枪口')
    for item in seg['contacts']:
        only(item,'comp shot volley placement inferred branch','命中分配')
        key=w.key(item['comp'],item['shot']);bid=item['volley']
        require(key in rules and key not in seen and bid in shots,'每条命中末段只能绑定一次 '+str(item))
        tag=item.get('branch')
        require('inferred'not in item or type(item['inferred'])is bool,'推定标记应为布尔值')
        require('branch'not in item or isinstance(tag,str) and 0<len(tag.strip())<=120,'无效分支标识')
        require((bid,tag)not in branch_ids and (bid,None)not in branch_ids and (tag or bid not in paired),
                '一组发射命中多个对象时，须逐一列出唯一分支标识')
        branch_ids.add((bid,tag))
        seen.add(key);rule=rules[key];path=list(w.scene.prefix(key[0],item.get('placement')))+[rule['shot']]
        require(shots[bid]['at']<=w.row(key)['f']<rule['start'],'命中末段早于开火')
        paired.setdefault(bid,[]).append((rule,path))
        if item.get('inferred'):w.stats['inferred_links']+=1
    require(set(rules)==seen,'存在未绑定的命中末段')
    w.stats.update(paired_volleys=len(paired),unpaired_volleys=len(shots)-len(paired),
                   shared_volleys=sum(len(rows)>1 for rows in paired.values()))
    for bid,burst in shots.items():
        track=tracks[burst['track']];at=burst['at'];wid=burst['weapon']
        choices=opts_by_slot(cfg,track,sockets=sockets)
        idx=max(i for i,st in enumerate(track['states'])if st['at']<=at)
        require(track['states'][idx]['weapon']==wid and len(burst['shots'])==1,'分段齐射需要一个整体弹幕预合成')
        path=burst['shots'][0]['path'];k=w.path(path);l=w.row(k)
        require(l['f']==at,'弹幕头帧不一致 '+bid)
        pairs=paired.get(bid,[])
        paths=[path]+[p for p,b in choices]+[sp for rule,sp in pairs]
        clock(w,paths);depth=shared(w,paths)
        nominal=keypos(w,choices[idx][0],at,choices[idx][1],depth)
        def d_muzzle(owner,t):
            return '('+muzzle(w,owner,track,choices,t,depth)+'-'+js(nominal)+')'
        d_end='[0,0]'
        until=l['t']
        for rule,sp in pairs:
            hit=rule['start']
            target=sp[:-1]+[rule['target']];end=w.path(sp)
            require(w.scene.sole(*end,w.row(end)['f']),'末段预合成有重叠实例')
            e,base=impact(w,rule,sp,opts)
            pos=property_at(w.row(end),'p',hit)
            require(dist(pos,base)<1.1,'原始弹道没有在身上结束')
            launch=w.reference(end,k)
            # B is already in local coordinates. Convert only the muzzle residual in a nested shot.
            local=local_delta(w,end,sp,d_muzzle(end,'a'),depth)
            if len(pairs)>1:
                # A shared stream has one trunk. Each child inherits its displacement at
                # separation and aims independently. Moving one victim cannot pull its siblings.
                branch=e+'var a='+launch+'.inPoint;\n'
                branch+='var split=linear(inPoint,a,'+sec(until)+','+local+',[0,0]);\n'
                branch+='value+linear(time,inPoint,b,split,B-'+js(pos)+');'
                w.expr(end,'p','分支独立命中',branch)
                w.stats['terminals']+=1
                w.stats['branch_hits']+=1
                continue
            code=e+'var a='+launch+'.inPoint;\nvar D=linear(time,a,b,'+local+',B-'+js(pos)+');\nvalue+D;'
            w.expr(end,'p','末段追踪命中',code)
            w.stats['terminals']+=1
            # Read the same target control for the launch piece as for the terminal. Its position
            # is not sampled here, avoiding a loop between launch and terminal expressions.
            terminal=w.reference(k,end);body=w.reference(k,w.path(target));b=sec(hit)
            original=keypos(w,target,hit,rule.get('offset',[0,0]),depth)
            p='T.toComp(T.anchorPoint.valueAtTime(b)+S.effect("命中偏移")(1).valueAtTime(b),b)'
            for cid,i,gate in reversed(w.scene.chain(sp)[depth:-1]):
                p=w.reference(k,(cid,i))+'.toComp('+p+',b)'
            d_end='(function(S,b){var T=S.effect("受击对象")(1);if(!T)T='+body+';return '+p+'-'+js(original)+';})('+terminal+','+b+')'
            until=hit
        code='var a=inPoint;var D=linear(time,a,'+sec(until)+','+d_muzzle(k,'a')+','+d_end+');\nvalue+'+local_delta(w,k,path,'D',depth)+';'
        role='分支共用发射'if len(pairs)>1 else '分段发射与目标'if pairs else '发射与原远点'
        w.expr(k,'p',role,code)
        weapon_bank(w,cfg,track,path,'inPoint')
        w.trial('fire',(track['id'],idx,min(len(pairs),2)),w.path(track['actor']),k,at)
        w.stats['volleys']+=1
    for q in seg.get('flashes',[]):
        only(q,'track path','枪焰')
        track=tracks[q['track']];path=q['path'];k=w.path(path);l=w.row(k)
        choices=opts_by_slot(cfg,track,sockets=sockets)
        paths=[path]+[p for p,b in choices];clock(w,paths);depth=shared(w,paths)
        rows=[]
        for f in range(l['f'],l['t']):
            now=max(i for i,s in enumerate(track['states'])if s['at']<=f)
            source,bias=choices[now]
            rows.append([f,*keypos(w,source,f,bias,depth)])
        w.control(k,'原始枪口','point',rows)
        exp=muzzle(w,k,track,choices,'time',depth)
        code='var D='+exp+'-effect("原始枪口")(1);\nvalue+'+local_delta(w,k,path,'D',depth)+';'
        w.expr(k,'p','分段枪焰随枪',code)
        w.stats['flashes']+=1
    for item in seg.get('followers',[]):
        only(item,'path socket at offset','附加跟随')
        path=item['path'];k=w.path(path);source=item['socket'];at=item['at']
        require(type(at)is int and 0<=at<w.scene.n and w.path(source)!=k,'无效附加跟随时刻或目标')
        clock(w,[path,source]);depth=shared(w,[path,source])
        d=delta(w,k,source,at,vector(item.get('offset',[0,0]),'附加跟随'),depth)
        w.expr(k,'p','触地跟随','var D='+d+';\nvalue+'+local_delta(w,k,path,'D',depth)+';')
        w.stats['followers']+=1

def bind(w,cfg,options):
    tracks={t['id']:t for t in cfg['tracks']}
    for q in options.get('ground',[]):only(q,'comp effect','落地爆炸')
    for t in tracks.values():
        install_switch(w,t)
        trigger(w,cfg,t)
    if cfg.get('mode','linked')=='linked':
        require('segments'not in options,'连续弹道无需分段配置')
        linked(w,cfg,tracks,options)
    else:
        require(cfg['mode']=='segments' and 'segments'in options,'旧式分段工程须明确指定每次命中来自哪组弹幕')
        staged(w,cfg,tracks,options)
    for q in options.get('ground',[]):
        require(w.key(q['comp'],q['effect'])in w.linked_impacts,'定点效果未绑定命中')
