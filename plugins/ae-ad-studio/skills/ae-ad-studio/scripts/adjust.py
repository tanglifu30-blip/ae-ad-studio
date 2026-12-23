"""Bounded local AE translation repair. No edits to assets, timing, rules or existing projects."""
import copy
import math
from core import require,fingerprint
from rules import active,find,loc
from timeline import sample,keyed,vec
from probes import bounded,interval

def mode(layer,k):
    c=layer['curve']
    return c if isinstance(c,str)else c.get(k,'linear')

def placement(doc,comp,layer,frame):
    """Map MASTER deltas to a uniquely placed layer, refusing unsupported transformations."""
    c=loc(doc,comp)
    l=find(c,layer)
    require(l.get('id')==layer and 'parent'not in l and mode(l,'p')=='linear' and not l.get('remap'),
            '只处理有稳定编号、无父级、线性位置且未重映射的图层')
    idx=next(i for i,v in enumerate(c['layers'])if v is l)
    require(not any(v.get('parent')==idx for v in c['layers']),'不自动移动带有子图层的控制层')
    visited=set();chain=[]
    while c['id']!=doc['master']:
        require(c['id']not in visited,'合成循环')
        visited.add(c['id'])
        uses=[(parent,a)for parent in doc['comps']for a in parent['layers']if a.get('src')==c['id']]
        require(len(uses)==1,'共享预合成需要先隔离受影响的实例')
        c,outer=uses[0]
        chain.append(outer)
    f=frame
    for outer in reversed(chain):
        require(active(outer,f)and 'parent'not in outer and 'remap'not in outer and
                outer['s']==[100,100]and outer['r']==0,'嵌套存在缩放、旋转、重映射或不可见，不能套用屏幕差值')
        f-=outer['start']
    require(active(l,f),'动作发生时目标图层未启用')
    return l,f

def retime_position(layer,targets):
    # Keys just outside edits prevent linear interpolation changing protected frames.
    old=layer['p']
    keys={f:[x,y]for f,x,y in old}if keyed(old)else {}
    for f in targets:
        for n in (f-1,f+1):
            if layer['f']<=n<layer['t']and n not in keys and n not in targets:
                keys[n]=sample(old,n)
    keys.update(targets)
    layer['p']=[[f,*keys[f]]for f in sorted(keys)]
    for f in range(layer['f'],layer['t']):
        if f not in targets:
            require(math.dist(sample(old,f),sample(layer['p'],f))<1e-6,'保护帧的图层位置发生变化')

def visible(intervals,f):
    return any(lo<=f<hi for lo,hi in intervals)

def visibility_targets(spec,obs,binding):
    """Only a measured visibility mismatch and its immediate neighbors may guide an occlusion correction."""
    a,b=binding['range']
    require(spec.get('edge','runs')=='runs' and 'expected'not in spec and not spec.get('tolerance_frames',0) and
            obs['state']=='fail'and obs['reference'] and spec['range'][0]<=a<b<=spec['range'][1] and
            'trigger_px'not in binding and binding.get('guide'),'遮挡纠偏需要完整逐帧可见性差异、零帧容差与逐帧依据')
    mismatches={f for f in range(a,b)if visible(obs['reference'],f)!=visible(obs['output'],f)}
    require(mismatches,'此范围没有实际可见性偏差')
    return {f:dict(px=None,anchor=f in mismatches) for f in range(a,b)
            if f in mismatches or f-1 in mismatches or f+1 in mismatches}

def propose(j,doc,metrics,bindings):
    require(isinstance(bindings,list)and 0<len(bindings)<=512,'纠偏绑定应为非空数组')
    candidate=copy.deepcopy(doc)
    probes={x['name']:x for x in doc['review']['probes']}
    observations={x['name']:x for x in metrics}
    log=[];groups={}
    for b in bindings:
        require(isinstance(b,dict)and set(b)<={'probe','comp','layer','range','limit','guide','axis','trigger_px'}
                and all(isinstance(b[k],str)and b[k]for k in ('probe','comp','layer'))
                and interval(b['range'],j) and bounded(b['limit'],.01,max(j['width'],j['height'])*.25),'纠偏图层、主帧范围或位移上限错误')
        title=b['probe'];cid=b['comp'];lid=b['layer'];a,end=b['range']
        spec=probes[title];obs=observations[title]
        require(spec['type']in ('landmark','event')and obs['definition']==fingerprint(spec),'纠偏需要本轮独立实测的地标或可见性记录')
        event=spec['type']=='event'
        if event:
            rows=visibility_targets(spec,obs,b)
        else:
            rows={m['frame']:m for m in obs['measurements']if a<=m['frame']<end}
            require(rows and len(rows)==sum(a<=m['frame']<end for m in obs['measurements']),'指定范围无采样或同帧目标不唯一，应拆成独立地标')
        axis=b.get('axis','xy'); trigger=b.get('trigger_px',spec.get('tolerance_px',0))
        require(axis in ('x','y','xy') and bounded(trigger,0,spec.get('tolerance_px',0)),'仅支持明确的轴，不能上调原始容差')
        guide={}
        require(isinstance(b.get('guide',[]),list),'补点应为数组')
        for row in b.get('guide',[]):
            require(isinstance(row,list) and len(row)==4 and type(row[0])is int and row[0]in rows and
                row[0]not in guide and vec(row[1:3],2)and isinstance(row[3],str) and row[3].strip(),
                '补点必须对应本轮唯一取样，给出帧号、dx、dy 和逐帧证据')
            guide[row[0]]=row
        if event:
            anchors={f for f in guide if rows[f]['anchor']}
            require(anchors and all({n-1,n,n+1}&anchors for n in guide),'遮挡补点只能处理实测异常与其紧邻帧')
        for frame,r in rows.items():
            reason=''
            if frame in guide:
                _,dx,dy,reason=guide[frame]
                require(r['px']is None or r['px']>trigger,'画面已经达标，不可用补点强改')
            elif r['px'] is None or r['px']<=trigger:continue
            else:
                dx,dy=(a-b for a,b in zip(r['reference'][:2],r['output'][:2]))
            if axis=='x':dy=0
            if axis=='y':dx=0
            require(.00001<math.hypot(dx,dy)<=b['limit'],f'{title} F{frame} 修正为零或超过限定幅度')
            l,f=placement(candidate,cid,lid,frame)
            edits=groups.setdefault((cid,lid),{})
            require(f not in edits,'同一位置键出现多组推断，必须先判明具体原因')
            old=sample(l['p'],f)
            edits[f]=[round(old[0]+dx,5),round(old[1]+dy,5)]
            log.append(dict(frame=frame,local=f,comp=cid,layer=lid,probe=title,before=old,after=edits[f],
                            reason=reason or '两侧独立观测的差值',method='visibility'if event else 'guided'if reason else 'measured',initial_px=r['px']))
    for (cid,lid),edits in groups.items():retime_position(find(loc(candidate,cid),lid),edits)
    return candidate,sorted(log,key=lambda t:(t['frame'],t['comp'],t['layer']))

def regression(before,after,changes):
    """Keep the original contract. No disappearance, new missed sample, or trade-off across other tests."""
    require(len(before)==len(after),'复测数量不一致')
    problems=[];repaired=[]
    for a,b in zip(before,after):
        name=a['name']
        require(a['definition']==b['definition']and name==b['name'],'保护规则已被替换')
        if b['state']=='fail' or (a['state']=='pass'and b['state']!='pass'):
            problems.append({'name':name,'reason':b.get('reason','复测退化')})
        if 'measurements'not in a:
            targeted=[q for q in changes if q['probe']==name]
            if targeted:
                require(a['state']=='fail' and a.get('edge')=='runs'and a['reference']and 'expected'not in a
                    and a['reference']==b['reference']and a['output']!=a['reference']and a['tolerance_frames']==b['tolerance_frames']==0
                    and all(q['method']=='visibility'for q in targeted),'缺少原始遮挡偏差或复测依据发生变化')
                if b['state']!='pass' or b['output']!=a['reference']:
                    problems.append({'name':name,'reason':'可见段、消失和重现过程未完全对齐'})
                else:
                    for q in targeted:
                        f=q['frame']
                        repaired.append(dict(name=name,frame=f,visible_before=visible(a['output'],f),visible_after=visible(b['output'],f),
                            visible_reference=visible(a['reference'],f),verified_runs=b['output']))
            if a['state']=='manual'and b['state']=='manual'and b.get('output')!=a.get('output'):
                problems.append({'name':name,'reason':'缺少基线的事件发生变化'})
            continue
        for m,n in zip(a['measurements'],b['measurements'],strict=True):
            f=m['frame']
            require(f==n['frame'] and m.get('seed')==n.get('seed'),'取样位置变化')
            modified=any(q['frame']==f and q['probe']==name for q in changes)
            if m['px']is not None and n['px']is None:
                problems.append({'name':name,'frame':f,'reason':'原本可量的点变得不可测'})
            if modified:
                old_px=m['px'];new_px=n['px']
                if ('primary'in m)!=('primary'in n) and old_px is not None:
                    # Never compare a box corner in one pass to a centroid in the next.
                    if 'primary'in m:new_px=n.get('alternate_px')
                    else:old_px=m.get('alternate_px')
                if new_px is None or new_px>a['tolerance_px'] or (old_px is not None and new_px>=old_px) or (
                        m['px'] is not None and old_px is None):
                    problems.append({'name':name,'frame':f,'reason':'本次改动未实测改善或仍超标'})
                else:repaired.append(dict(name=name,frame=f,before=old_px,after=new_px))
    require(len(problems)>0 or len(repaired)==len(changes),'修正清单没有逐项复测')
    return dict(accepted=not problems,problems=problems,repaired=repaired)

