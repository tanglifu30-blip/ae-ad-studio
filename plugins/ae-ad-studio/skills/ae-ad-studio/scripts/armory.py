"""R15. Explicit weapon identities, pickup prerequisites, readable counters and owner time lines."""
from collections import Counter
from math import dist
from core import require,name
from coordinates import route,present,index_in
from timeline import vec,numeric

def window(start,end,n,note):
    require(type(start)is int and type(end)is int and 0<=start<end<=n,note+' 帧段越界')
    return range(start,end)

def only(obj,keys,note):
    require(isinstance(obj,dict) and set(obj)<=set(keys.split()),note+' 包含未知字段 '+str(set(obj)-set(keys.split()) if isinstance(obj,dict)else type(obj)))

def source(layer,expected,weapon,note):
    require(isinstance(expected,str)and expected,note+' 缺少美术标识')
    if expected=='$shape':
        require(layer['kind']=='shape'and layer.get('weapon')==weapon,note+' 形状层与武器不符')
    else:require(layer['kind']=='src'and layer.get('src')==expected,note+' 引用错误，预期 '+expected)
    require(layer.get('weapon',weapon)==weapon,note+' 武器标识冲突')

def path_mark(space,ref,label,f):
    cid,i,l=space.ref(ref)
    return [label,cid,len(space.cs[cid]['layers'])-i,f]

def trigger(space,cue,at,note):
    only(cue,'path edge src at',note)
    ref=cue['path'];edge=cue.get('edge','off')
    layer=space.ref(ref)[-1]
    if 'src'in cue:require(layer.get('src')==cue['src'],note+' 事件图案错误')
    f=cue.get('at',at)
    require(type(f)is int and 0<=f<space.n and edge in ('on','off'),note+' 切换事件时间或类型无效')
    require([space.live(ref,f-1),space.live(ref,f)]==([True,False] if edge=='off'else [False,True]),note+' 事件边界不符 F'+str(f))
    return path_mark(space,ref,note,f if edge=='on'else f-1)

def _rows(c,values,end,prefix,label):
    require(isinstance(values,list) and values,label+' 缺少读数')
    ids=set()
    for idx,(f,key,text) in enumerate(values):
        stop=end if idx+1==len(values)else values[idx+1][0]
        frames=window(f,stop,c['n'],label)
        slot=index_in(c,key);l=c['layers'][slot]
        require(slot not in ids and l['kind']=='text'and l['text']==str(text),label+' 数字、符号或顺序错误 '+str(key))
        require((l['f'],l['t'])==(f,stop),label+' 读数重叠或空档 F'+str(f)+'–'+str(stop))
        require(all(present(l,t)for t in frames),label+' 读数有隐藏帧 '+str(key))
        ids.add(slot)
    if prefix:
        expected={i for i,l in enumerate(c['layers'])if l.get('id','').startswith(prefix)}
        require(ids==expected,label+' 有漏检或多余的读数层')

def counter(space,item,definitions):
    only(item,'id comp type values end prefix flash flash_prefix barrel icon icon_src break drop weapon until paths readability','读数')
    key=name(item['id']);c=space.cs[item['comp']];label='计数 '+key
    vals=item['values'];end=item['end'];_rows(c,vals,end,item.get('prefix'),label)
    start=vals[0][0];until=item.get('until',end)
    window(start,until,c['n'],label)
    require(end<=until,label+' 读数超过有效期')
    if 'paths'in item:
        paths=[space.prefix(c['id'],ref)for ref in item['paths']]
        require(paths and all(paths),label+' 缺少远近景路径')
        for t in range(start,until):
            active=[path for path in paths if space.live(path,t)]
            require(len(active)==1,label+' 远近景交接出现重叠或空档 F'+str(t))
            path=active[0];l=space.ref(path)[2]
            from coordinates import local_time
            require(abs(local_time(l,space.time(path,t))-t)<.0001,label+' 远近景时钟错位 F'+str(t))
    result=dict(id=key,comp=c['id'],states=len(vals),first=vals[0][2],last=vals[-1][2],changes=len(vals)-1,flashes=0)
    if item.get('type','durability')=='display':
        require(not set(item).intersection({'drop','break','weapon'}),'门牌读数不能充当掉落事件')
        return result
    require(item.get('type','durability')=='durability',label+' 未知计数类型')
    nums=[row[2]for row in vals]
    require(all(type(x)is int and x>=0 for x in nums)and all(a>b for a,b in zip(nums,nums[1:])),label+' 耐久值没有严格递减')
    def get(k):return c['layers'][index_in(c,k)]
    def enabled(l,lo,hi):
        require([l['f'],l['t']]==[lo,hi] and all(present(l,f)for f in window(lo,hi,c['n'],label)),label+' 显隐不符 '+l['name'])
    body=get(item['barrel']);icon=get(item['icon']);broken=nums[-1]==0
    source(icon,item['icon_src'],item.get('weapon',key),label+' 悬浮武器')
    enabled(body,start,until);enabled(icon,start,until)
    require(body is not icon and body['kind']!='null',label+' 桶体和图标必须是不同画面层')
    flashes=set();occupied=set()
    for f,t,slot in item.get('flash',[]):
        l=get(slot);enabled(l,f,t)
        require(start<=f<t<=until and not occupied.intersection(range(f,t))and l['kind']!='null',label+' 受击闪光未与物件同步')
        require(any(f<=v[0]<t for v in vals[1:]),label+' 受击区间没有扣减')
        occupied.update(range(f,t));flashes.add(index_in(c,slot))
    if item.get('flash_prefix'):
        expect={i for i,l in enumerate(c['layers'])if l.get('id','').startswith(item['flash_prefix'])}
        require(expect==flashes,label+' 存在未登记的黄闪或缺少闪光层')
    result.update(flashes=len(flashes),depleted=broken)
    if not broken:
        require(not set(item).intersection({'break','drop','weapon'})and not any(
            l.get('combat_role')in ('drop','break')for l in c['layers']),label+' 耐久未归零却触发掉落')
        return result
    require('break'in item and 'drop'in item and 'weapon'in item,label+' 缺少破碎、拾取或换装')
    burst=get(item['break']);drop=get(item['drop'])
    require(len(set(map(id,[body,icon,burst,drop])))==4 and burst['kind']!='null',label+' 桶、图标、破碎、掉落须各自独立')
    require(burst['f']==until and present(burst,until)and drop['f']>=until and end<=until,label+' 归零、击碎和掉落时序不符')
    enabled(drop,drop['f'],drop['t'])
    wid=name(item['weapon'])
    require(definitions[wid]['icon']==item['icon_src'],label+' 拾取图案与武器表不符')
    source(drop,item['icon_src'],wid,label+' 拾取图案')
    result.update(weapon=wid,zero=vals[-1][0],broken=until,drop=drop['f'],collected=drop['t'])
    return result

def inspect(space,config):
    only(config,'weapons tracks counters volleys mode tolerance_px max_step_px','combat')
    defs=config['weapons'];tracks=config['tracks'];mode=config.get('mode','linked')
    require(mode in ('linked','segments')and isinstance(defs,dict)and defs and isinstance(tracks,list) and tracks,
            '请声明武器表、持有者和校验方式')
    for wid,design in defs.items():
        name(wid);only(design,'held projectile flash impact icon muzzles cadence cores radius color arc flash_frames','武器 '+wid)
        require(all(isinstance(design[k],str) and design[k] for k in ('held','projectile')),'武器缺少持有图或弹道外观')
        sockets=design.get('muzzles')
        require(isinstance(sockets,list)and sockets and all(vec(q,2)for q in sockets),'需逐个标出枪口 '+wid)
        require(len({tuple(q)for q in sockets})==len(sockets),'同一武器有重合枪口 '+wid)
        if 'cadence'in design:
            lo,hi=design['cadence']
            require(type(lo)is int and type(hi)is int and 1<=lo<=hi,'射速区间无效')
    counters={}
    for item in config.get('counters',[]):
        record=counter(space,item,defs)
        require(record['id']not in counters,'计数标识重复')
        counters[record['id']]=record
    equip=[];launch={};consumed=Counter();owners=set();actors=set()
    for track in tracks:
        only(track,'id actor start end states pool slots','射手')
        who=name(track['id']);actor=route(track['actor']);lo,hi=track['start'],track['end']
        window(lo,hi,space.n,who)
        require(who not in owners and space.identity(actor) not in actors,'重复的射手或同一实例 '+who)
        owners.add(who);actors.add(space.identity(actor))
        stages=track['states']
        require(isinstance(stages,list) and stages and stages[0]['at']==lo,who+' 初始装备有空档')
        held={space.identity(row['held']):row['held']for row in stages}
        for extra in track.get('slots',[]):held[space.identity(extra)]=extra
        for z,row in enumerate(stages):
            only(row,'at weapon held launches cause boost offset idle',who+' 装备阶段')
            start=row['at'];end=stages[z+1]['at'] if z+1<len(stages)else hi
            active=window(start,end,space.n,who);wid=name(row['weapon']);design=defs[wid]
            ref=route(row['held']);cid,idx,weapon=space.ref(ref)
            note=who+' / '+wid
            source(weapon,design['held'],wid,note+' 持枪层')
            require(space.identity(actor)!=space.identity(ref),note+' 武器和身体应分层')
            if 'offset'in row:require(vec(row['offset'],2),note+' 握点偏移须是二维坐标')
            if 'offset'not in row:
                require(space.identity(ref)[:len(actor)]==space.identity(actor),note+' 独立武器必须提供相对射手的握点 offset')
            refs=[path_mark(space,ref,'持枪',start),path_mark(space,actor,'射手',start)]
            if z:refs.append(path_mark(space,stages[z-1]['held'],'上一把',start-1))
            if z:require('cause'in row,note+' 新武器没有获取依据')
            if 'cause'in row:
                cue=row['cause']
                if 'counter'in cue:
                    only(cue,'counter path icon_offset drop_offset grip_offset snap_px','拾取')
                    if 'snap_px'in cue:require(numeric(cue['snap_px'])and cue['snap_px']>0,note+' 修正位移上限错误')
                    item=counters[cue['counter']];k=space.prefix(item['comp'],cue['path'])
                    require(item.get('weapon')==wid and item.get('depleted')and k,note+' 未获得指定武器')
                    origin=next(obj for obj in config['counters'] if obj['id']==item['id'])
                    target=k+(origin['drop'],)
                    require(start==item['collected']and space.time(target,start-1)==item['collected']-1
                         and space.live(target,start-1)and not space.live(target,start),note+' 拾取终点和换装未衔接')
                    require(all(space.live(target,f)and space.time(target,f)==f for f in range(item['drop'],start)),note+' 拾取过程丢失或变速')
                    previous=k+(origin['icon'],)
                    drop_offset=cue.get('drop_offset',[0,0])
                    icon=space.position(previous,item['broken']-1,cue.get('icon_offset',[0,0]))
                    take=space.position(target,item['drop'],drop_offset)
                    last=space.position(target,start-1,drop_offset)
                    hand=space.position(ref,start,cue.get('grip_offset',[0,0]))
                    item['handoff_px']=[round(dist(icon,take),4),round(dist(last,hand),4)]
                    if mode=='linked':
                        limit=config.get('tolerance_px',1)
                        require(dist(icon,take)<=limit,note+' 掉落首帧偏离原图标')
                        require(dist(last,hand)<=limit,note+' 拾取末帧没有接到持枪层')
                        item['handoff']='verified'
                    else:item['handoff']='observed_only'
                    consumed[item['id']]+=1
                    refs.extend([path_mark(space,previous,'原图标',item['broken']-1),
                                 path_mark(space,k+(origin['break'],),'破碎',item['broken']),
                                 path_mark(space,target,'拾取',start-1)])
                else:
                    require(cue.get('at',start)==start,note+' 获取与换装时刻不同')
                    refs.append(trigger(space,cue,start,'换装依据'))
            if 'boost'in row:
                boost=row['boost']
                require(boost.get('edge')=='on' and start<=boost.get('at',start)<end,note+' 升级光时间不在本阶段')
                refs.append(trigger(space,boost,start,'升级光'))
            for f in active:
                require(space.live(actor,f),note+' 射手未启用 F'+str(f))
                live=[k for k,path in held.items()if space.live(path,f)]
                require(live==[space.identity(ref)],note+' 旧枪残留、换枪提前或空手 F'+str(f))
                if 'offset'in row:
                    require(dist(space.position(actor,f,row['offset']),space.position(ref,f))<=config.get('tolerance_px',1),
                        note+' 握点脱手 F'+str(f))
            fs=row['launches']
            require(isinstance(fs,list)and all(type(t)is int and t in active for t in fs)and fs==sorted(set(fs)),
                    note+' 发射排期越界、乱序或重复')
            require(fs or (isinstance(row.get('idle'),str)and row['idle'].strip()),note+' 缺少发射时刻或停火说明')
            if 'cadence'in design:
                a,b=design['cadence']
                require(all(a<=y-x<=b for x,y in zip(fs,fs[1:])),note+' 发射间隔不符')
            equip.append(dict(track=who,weapon=wid,start=start,end=end,first=fs[0]if fs else None,
                              count=len(fs),refs=refs))
            for f in fs:launch[who,f]=row
    require(all(consumed[k]==1 for k,r in counters.items()if r.get('depleted')),'掉落后未换装或重复拾取')
    return dict(equipped=equip,counters=list(counters.values()),tracks=len(owners),
                switches=len(equip)-len(owners),scheduled=len(launch)),launch
