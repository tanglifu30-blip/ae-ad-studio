"""R14. World-local direction contracts. The uncompressed path wins over an AE approximation."""
from core import Problem,require,math
from timeline import attachment,keyed,numeric,properties,sample,vec,layer
from collections import Counter
import copy

def direction(x):
    require(isinstance(x,str)and x in ('left','right'),'原画朝向或初始朝向必须是 left 或 right')
    return -1 if x=='left'else 1

def tag(x):return 'right'if x>0 else 'left'

def curve(l,k):
    u=l['curve']
    return u if isinstance(u,str)else u.get(k,'linear')

def value(l,key,f):return sample(l[key],f,curve(l,key)=='hold')

def ref(c,key):
    from rules import find
    require(type(key)is int or isinstance(key,str) and bool(key),'必须指定有效的图层序号或名称')
    row=find(c,key)
    return next(i for i,x in enumerate(c['layers'])if x is row)

def dimensions(scale):
    """Only direction changes sign. Resizing animation goes on a nonreflecting ancestor."""
    rows=[a[1:]for a in scale]if keyed(scale)else[scale]
    require(rows and all(vec(a,2)and a[1]>0 and abs(abs(a[0])-a[1])<1e-5 for a in rows),'身体缩放须等比且纵向为正')
    require(all(abs(a[1]-rows[0][1])<1e-5 for a in rows),'请把动画缩放放到独立的正向轨迹父层')
    return rows[0][1]

def _parents(c,l):
    seen=set()
    while 'parent'in l:
        i=l['parent']
        require(type(i)is int and 0<=i<len(c['layers'])and i not in seen,'父级索引错误或成环')
        seen.add(i);l=c['layers'][i]
        yield i,l

def validate_base(c,l):
    require(l['kind']=='src'and l.get('visible',True),'角色层应为已启用的预合成')
    require(l['r']==0 and not any(l.get(k)for k in ('remap','motion','adjust','effects','mask','stretch','time_reverse')),
            '请把旋转、模糊、特效或时间变换与转身预合成分开')
    require(l.get('mode','NORMAL')=='NORMAL','身体需要正常混合模式')
    require(0<=l['f']<l['t']<=c['n'],'角色区间越界')
    properties(l['s'],2,'转身')
    size=dimensions(l['s'])
    for _,parent in _parents(c,l):
        require(parent['r']==0 and vec(parent.get('a',[0,0]) if parent['kind']in ('null','shape')else parent.get('a'),2),
                '方向轨迹的父级必须正向、无旋转，素材需明确锚点')
        for sx,sy in ([q[1:]for q in parent['s']] if keyed(parent['s'])else[parent['s']]):
            require(sx>0 and sy>0 and abs(sx-sy)<1e-5,'父级发生额外镜像、压扁或非等比缩放')
    return size

def _motion(c,l,spec,authored,epsilon):
    lo,hi=l['f'],l['t']
    route=spec.get('route')
    limit=spec.get('tolerance',.25)
    require(numeric(limit)and 0<=limit<=.5,'未经简化的轨迹与 AE 位置每轴最多允许半像素差异')
    if 'route'in spec:
        properties(route,2,'未经简化的路线')
        require(keyed(route) and route[0][0]<=lo and route[-1][0]>=hi-1,'原路线应覆盖角色全部有效帧')
    else:require('tolerance'not in spec,'没有原路线时不能指定拟合容差')
    coords=[];peak=0
    for f in range(lo,hi):
        pos=attachment(l,f,[0,0],c)
        if route:
            raw=sample(route,f)
            peak=max(peak,max(abs(a-b)for a,b in zip(raw,pos)))
            require(peak<=limit+1e-5,f'第 {f} 帧身体偏离原始路线，每轴最大 {peak:.4f} px')
            pos=raw
        coords.append(pos)
    def step(a,b):
        dx=b[0]-a[0]
        return (1 if dx>0 else -1)if abs(dx)>epsilon else 0
    first_step=step(*coords[:2])if len(coords)>1 else 0
    if 'initial'in spec:side=direction(spec['initial'])
    else:side=first_step or authored
    keys=[[lo,side]];held=0
    for f,(a,b)in enumerate(zip(coords,coords[1:]),lo+1):
        move=step(a,b)
        if not move:held+=1
        elif move!=side:
            side=move
            keys.append([f,side])
    return keys,held,peak,coords[-1]

def _index(doc):
    cfg=doc['review']['facing']
    require(isinstance(cfg,dict)and set(cfg)<={'native','units','exits','epsilon','isolated'},'朝向规则出现未知配置')
    sources=cfg.get('native')
    require(isinstance(sources,dict)and sources,'必须确认每个身体预合成的原画方向')
    comps={c['id']:c for c in doc['comps']}
    require(set(sources)<=set(comps),'方向只能绑定外层角色预合成，不可直接翻转 PNG 序列')
    isolated=cfg.get('isolated',[])
    require(isinstance(isolated,list)and len(set(isolated))==len(isolated)
            and all(cid in comps and cid!=doc['master'] for cid in isolated),'单独复核应指定不重复的非主合成')
    exits=cfg.get('exits',[])
    require(isinstance(exits,list)and len(set(exits))==len(exits) and set(exits)<set(sources),'退场源不全、重复或没有行进源')
    eps=cfg.get('epsilon',.001)
    require(numeric(eps)and 0<=eps<=.05,'水平噪声阈值须在 0 至 0.05 像素之间')
    native={k:direction(v)for k,v in sources.items()}
    bodies={(c['id'],i):(c,l)for c in doc['comps']for i,l in enumerate(c['layers'])if l.get('src')in sources}
    require(set(l['src']for _,l in bodies.values())==set(native),'有朝向源未实际挂载')
    specs={}
    require(isinstance(cfg.get('units',[]),list),'units 应为数组')
    for s in cfg.get('units',[]):
        require(isinstance(s,dict) and set(s)<={'comp','body','initial','route','tolerance','inherit','overlays','offset'},
                '未知实例参数。只声明原路线、接管关系、附属层和时间偏移')
        c=comps[s['comp']];k=(c['id'],ref(c,s['body']))
        require(k in bodies and k not in specs,'身体未绑定、重复或引用错误 '+str(k))
        specs[k]=s
    return comps,native,bodies,specs,set(exits),eps

def _check_overlay(c,i,l,spec,will_flip):
    specified=spec.get('overlays',[])
    require(isinstance(specified,list),'附属层须为数组')
    ids=[ref(c,k)for k in specified]
    require(i not in ids and len(set(ids))==len(ids),'附属层重复或指向自己')
    children=[j for j,v in enumerate(c['layers'])if v.get('parent')==i]
    linked=set(children)|set(ids)
    for k in linked:
        x=c['layers'][k]
        require(k in children or (l.get('parent')is not None and x.get('parent')==l['parent']),
                '血量或状态层没有共享同一位置轨迹 '+str(k))
        for a in ([row[1:] for row in x['s']] if keyed(x['s'])else [x['s']]):
            require(vec(a,2)and min(a)>0,'附属层有额外镜像或压扁 '+str(k))
    return children,sorted(linked),bool(children and will_flip)

def _fix(c,i,l,k,keys,size,children,flip,log):
    """Keep all local coordinates and existing child offsets intact; append, never reindex."""
    prop=l['s'];interp=l['curve']
    place=l.get('id',i)
    if children and flip:
        require(vec(l.get('a'),2),'附属层共用位置时必须明确身体锚点')
        j=len(c['layers'])
        ctrl=dict(kind='null',name='轨迹 · '+str(place)[:188],p=copy.deepcopy(l['p']),a=list(l['a']),
                  s=[size,size],f=min([l['f']]+[c['layers'][x]['f']for x in children]),
                  t=max([l['t']]+[c['layers'][x]['t']for x in children]),curve=dict(p=curve(l,'p')),label=9)
        if 'parent'in l:ctrl['parent']=l['parent']
        c['layers'].append(layer(ctrl,c['n'],c['w'],c['h']))
        for x in children:c['layers'][x]['parent']=j
        l['parent']=j;l['p']=list(l['a']);size=100
        log.append([c['id'],place,'parent',j,children])
    want=[[f,side*k*size,size]for f,side in keys]
    if len(want)==1:want=want[0][1:]
    old=curve(l,'s')
    if keyed(want) and old!='hold':
        l['curve']={**({a:interp for a in ('p','r','o')if interp!='linear'} if isinstance(interp,str)else interp),'s':'hold'}
    if prop!=want or old!=curve(l,'s'):
        log.append([c['id'],place,'s',prop,want])
        l['s']=want

def clock_offsets(doc):
    """A contiguous subcomp may be split over many layers with the same start.
    Never guess a frame when a nested remap or repeated shot has several time origins.
    """
    from functools import lru_cache
    parents={}
    for c in doc['comps']:
        for item in c['layers']:
            if item.get('src'):parents.setdefault(item['src'],[]).append((c['id'],item))
    @lru_cache(None)
    def clocks(cid):
        if cid==doc['master']:return frozenset([0])
        result=set()
        for parent,l in parents.get(cid,[]):
            if l.get('remap')or not l.get('visible',True):
                if l.get('visible',True):result.add(None)
                continue
            for shift in clocks(parent):
                result.add(None if shift is None else shift+l['start'])
            if len(result)>128:return frozenset([None])
        return frozenset(result)
    return clocks

def compute(doc,*,repair_log=None,collect=None,only=None):
    """All instances of each declared source are included, even if no overrides are supplied."""
    comps,native,objects,params,exits,eps=_index(doc)
    master=doc['master'];max_f=comps[master]['n']
    shifts=clock_offsets(doc)
    stats=Counter();by_src=Counter();bad=[];switches=[];joins=[];sampled=set();local_only=[];used=set();peak=0
    completed={};repairing=repair_log is not None
    for cid,i in sorted(objects,key=lambda k:objects[k][1]['src']in exits):
        c,l=objects[cid,i];key=(cid,i)
        spec=params.get(key,{})
        source=l['src'];authored=native[source]
        ident=l.get('id',i)
        anchor=f'{cid} / {ident}'
        mappings=shifts(cid)
        off=spec.get('offset',next(iter(mappings))if len(mappings)==1 else None)
        if 'offset'in spec and mappings and None not in mappings:
            require(off in mappings,'声明的主合成帧偏移与真实嵌套不符 '+anchor)
        require(off is None or type(off)is int and -c['n']<off<max_f,'主合成映射超出帧范围 '+anchor)
        size=validate_base(c,l)
        for no,parent in _parents(c,l):
            require((cid,no) not in objects,'角色不能再挂在另一朝向身体下 '+anchor)
        is_exit=source in exits
        require(l['start']<=l['f'] and l['t']-l['start']<=comps[source]['n'],'身体预合成取帧越界 '+anchor)
        if is_exit:
            require(l['f']==l['start'] and l['t']-l['f']==comps[source]['n'],'退场外层须完整播放，不能截掉开头或结尾 '+anchor)
        require(('inherit'in spec)==is_exit,'退场实例必须且只能用 inherit 绑定行进层 '+anchor)
        if is_exit:
            target=spec['inherit']
            require(isinstance(target,list)and len(target)==2 and not any(k in spec for k in ('initial','route','tolerance')),
                    '退场应继承移动方向，不能重新指定路线 '+anchor)
            origin=comps[target[0]]
            prev=target[0],ref(origin,target[1])
            require(prev in completed and prev not in used,'退场必须对应唯一行进层 '+anchor)
            used.add(prev)
            moment,position,side,previous_offset=completed[prev]
            require(cid==prev[0] or (off is not None and previous_offset is not None),'跨合成接管需有明确时间映射 '+anchor)
            require(moment==l['f']+(off or 0),'退场与行进的时间没有衔接 '+anchor)
            here=attachment(l,l['f'],[0,0],c)
            require(math.dist(here,position)<=.5,'退场锚点没有接到原目标 '+anchor)
            keys=[[l['f'],side]];held=l['t']-l['f']
            stats['handoffs']+=1
        else:
            keys,held,error,_=_motion(c,l,spec,authored,eps)
            peak=max(peak,error)
            completed[key]=(l['t']+(off or 0),attachment(l,l['t'],[0,0],c),keys[-1][1],off)
        flip=any(direction0!=authored for _,direction0 in keys)
        children,links,bound=_check_overlay(c,i,l,spec,flip)
        require(not any((cid,q)in objects for q in links),'身体与附属物身份冲突 '+anchor)
        if repairing:
            if only is None or (cid,i)in only:
                if bound:
                    # Preserve the identity of direct children once they become positive-track siblings.
                    assigned={ref(c,k)for k in spec.get('overlays',[])}
                    unlisted=sorted(set(children)-assigned)
                    if unlisted:
                        if key not in params:
                            spec=dict(comp=cid,body=i)
                            doc['review']['facing'].setdefault('units',[]).append(spec)
                        spec.setdefault('overlays',[]).extend(unlisted)
                        repair_log.append([cid,ident,'overlays',unlisted])
                _fix(c,i,l,authored,keys,size,children,flip,repair_log)
            continue
        stats['overlays']+=len(links)
        stats['held']+=held
        stats['units']+=1;by_src[source]+=1
        stats['frames']+=l['t']-l['f']
        err=[];mismatch=0;first=None
        if bound:err.append('身体与附属层共用镜像父级，需先分离轨迹')
        if keyed(l['s']):
            if curve(l,'s')!='hold':err.append('转身必须使用保持插值')
            if any(f<l['f']or f>=l['t']for f,_,__ in l['s']):err.append('朝向键越过图层区间')
        if l.get('o')!=100 and keyed(l.get('o')):
            require(curve(l,'o')!='smooth','请用可采样的透明度标识可见段 '+anchor)
        def record(f):
            if off is not None and 0<=f+off<max_f:
                sampled.add(f+off)
                return f+off
            local_only.append([cid,ident,f])
            return None
        if is_exit or flip and len(keys)==1:
            f=l['f']
            joins.append(dict(comp=cid,body=ident,ae_layer=len(c['layers'])-i,frame=f,master=record(f),
                              direction=tag(keys[0][1]),hidden=value(l,'o',f)<=0,
                              event='exit'if is_exit else 'enter',previous=spec.get('inherit')))
        for f,side in keys[1:]:
            z=record(f)
            switches.append(dict(comp=cid,body=ident,index=i,ae_layer=len(c['layers'])-i,
                                 frame=f,master=z,direction=tag(side),hidden=value(l,'o',f)<=0))
        idx=0
        for f in range(l['f'],l['t']):
            if idx+1<len(keys)and keys[idx+1][0]<=f:idx+=1
            need=keys[idx][1]
            sx,sy=value(l,'s',f)
            if sx<0:stats['mirrored_frames']+=1
            if sy<=0 or abs(abs(sx)-size)>1e-5 or need*sx*authored<=0:
                mismatch+=1
                if first is None:
                    first=f
                    err.append('方向与位移不一致，应朝'+('右'if need>0 else'左'))
                    record(f)
        if err:
            bad.append(dict(comp=cid,body=ident,index=i,ae_layer=len(c['layers'])-i,first=first,
                            frames=mismatch,problems=err))
        stats['wrong_frames']+=mismatch
        if collect is not None:
            collect.append(dict(comp=cid,index=i,body=ident,src=source,offset=off,links=links,
                                keys=[[f,side*authored]for f,side in keys],magnitude=size))
    if repairing:return
    return dict(rule='R14',state='fail' if bad else 'pass',units=stats['units'],frames=stats['frames'],
        per_source=dict(by_src),held=stats['held'],mirrored_frames=stats['mirrored_frames'],
        overlays=stats['overlays'],handoffs=stats['handoffs'],turns=switches,joins=joins,peak_route_error=round(peak,6),
        wrong_frames=stats['wrong_frames'],bad_units=len(bad),issues=bad,review_frames=sorted(sampled),
        local_only=local_only,hidden_turns=sum(int(r['hidden'])for r in switches),
        note='按场景内位移与已确认原画方向复核图层。遮挡或画外目标需独立查看。')

