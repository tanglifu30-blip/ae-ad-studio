"""Frame-local constraints for moving props and state transitions in a single AE composition."""
from timeline import attachment, numeric, vec, sample, keyed
from core import require, Problem
import math

def visible(l,f):
    if not (l.get('visible',True) and l['f']<=f<l['t']):return False
    curve=l.get('curve','linear')
    mode=curve if isinstance(curve,str) else curve.get('o','linear')
    if mode=='smooth' and keyed(l['o']):
        # Only an exact key or two equal endpoints proves a declaration about eased opacity.
        rows=l['o']
        for a,b in zip(rows,rows[1:]):
            require(not (a[0]<f<b[0] and a[1]!=b[1]),f'第 {f} 帧为不透明度缓动，请按实渲检查')
    return sample(l['o'],f,mode=='hold')>0

def span(c,a,b):
    require(type(a)is int and type(b)is int and 0<=a<b<=c['n'],'局部时间段越界或为空')

def joint(doc,r,c):
    """Measure declared anchor offsets after mirroring, rotation, scale and the full parent chain."""
    from rules import find
    a,b=r['start'],r['end'];span(c,a,b)
    first,second=find(c,r['a']),find(c,r['b'])
    require(first is not second,'两个接触点必须属于不同图层')
    pa,pb=r.get('offset_a',[0,0]),r.get('offset_b',[0,0])
    tol=r['tolerance_px']
    require(vec(pa,2)and vec(pb,2)and numeric(tol)and 0<=tol<=max(c['w'],c['h'])*.2,'接触点坐标或容差无效')
    pairs=r.get('behind',[])
    require(isinstance(pairs,list) and all(isinstance(pair,list)and len(pair)==2 for pair in pairs),'遮挡顺序必须为二元组列表')
    def index(layer):return next(i for i,x in enumerate(c['layers'])if layer is x)
    for back,front in pairs:
        rear,face=find(c,back),find(c,front)
        require(index(rear)<index(face),f'{back} 应位于 {front} 之后')
        require(any(visible(rear,f)and visible(face,f)for f in range(a,b)),f'{back}、{front} 没有重叠显示的帧')
    errors=[]
    for f in range(a,b):
        require(visible(first,f)and visible(second,f),f'第 {f} 帧连接对象已隐藏或已退出')
        lhs,rhs=attachment(first,f,pa,c),attachment(second,f,pb,c)
        delta=math.dist(lhs,rhs)
        require(delta<=tol,f'第 {f} 帧接触点 {r["a"]} / {r["b"]} 相差 {delta:.3f} px，容差 {tol}')
        errors.append(delta)
    return dict(frames=b-a,max_error_px=round(max(errors),4),peak_frame=a+errors.index(max(errors)),
                order_pairs=len(pairs),coordinate_space='comp')

def phases(doc,r,c):
    """Prove continuity of declared visible / hidden states, including boundaries and dwell times."""
    from rules import find
    start,end=r['start'],r['end'];span(c,start,end)
    parts=r['phases']
    require(isinstance(parts,list) and parts,'缺少状态段')
    cursor=start
    result=[]
    for item in parts:
        require(isinstance(item,dict)and set(item)<={'end','label','on','off','points'},'未识别的状态字段')
        stop=item['end'];span(c,cursor,stop)
        require(stop<=end,'状态越过约定的结束帧')
        on,off=item.get('on',[]),item.get('off',[])
        pts=item.get('points',[])
        require(all(isinstance(x,list)for x in (on,off,pts))and (on or off or pts),'状态段需要可见、隐藏或位置要求')
        status=[(k,find(c,k),flag) for keys,flag in ((on,True),(off,False))for k in keys]
        require(len({id(l)for _,l,_ in status})==len(status),'重复或冲突的状态要求')
        points=[]
        for q in pts:
            layer=find(c,q['layer']);delta=q.get('offset',[0,0])
            target=q['xy'];tol=q['tolerance_px']
            require(vec(target,2) and vec(delta,2) and numeric(tol) and 0<=tol<=max(c['w'],c['h'])*.2,'状态定位点无效')
            points.append((q['layer'],layer,delta,target,tol))
        for frame in range(cursor,stop):
            for key,l,wanted in status:
                require(visible(l,frame)==wanted,f'第 {frame} 帧 {key} 应'+('可见'if wanted else '隐藏'))
            for key,l,delta,target,tol in points:
                require(visible(l,frame),f'第 {frame} 帧 {key} 不可见')
                pos=attachment(l,frame,delta,c)
                err=math.dist(pos,target)
                require(err<=tol,f'第 {frame} 帧 {key} 距目标 {err:.3f} px，容差 {tol}')
        result.append(dict(start=cursor,end_exclusive=stop,label=item.get('label',''),frames=stop-cursor))
        cursor=stop
    require(cursor==end,'状态段没有覆盖完整区间')
    return dict(frames=end-start,phases=result,coordinate_space='comp')

