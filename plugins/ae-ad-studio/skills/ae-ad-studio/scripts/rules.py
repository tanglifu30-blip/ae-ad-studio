"""Layer-level contracts for events, controls and character continuity. Never infer success from a single similarity score."""
from timeline import *
import numpy as np
from contracts import joint,phases
CODES={'hit':'R01','badge':'R02','drive':'R03','cast':'R04','skills':'R05','joint':'R09','phases':'R10'}
def loc(doc,comp):
    found=[c for c in doc['comps']if c['id']==comp]
    require(len(found)==1,'合成不存在或重名 '+str(comp))
    return found[0]
def find(c,key):
    if type(key)is int:
        require(0<=key<len(c['layers']),'图层序号无效')
        return c['layers'][key]
    matches=[l for l in c['layers']if l.get('id')==key]
    if not matches:matches=[l for l in c['layers']if l.get('name')==key]
    require(len(matches)==1,'图层不存在或不唯一 '+str(key))
    return matches[0]
def active(l,f=None):
    if not l.get('visible',True):return False
    return (l['f']<=f<l['t']and sample(l['o'],f)>0)if f is not None else (max(t[1]for t in l['o'])>0 if keyed(l['o'])else l['o']>0)
def close_enough(a,b,tol,what):
    diff=math.dist(a,b)
    require(diff<=tol,f'{what}偏差 {diff:.2f}px 超过 {tol}px')
    return diff
def hit(doc,r,c):
    a,b,t=[find(c,r[k])for k in ('shot','effect','target')]
    start,end=r['start'],r['end'];tol=r['tolerance_px']
    require(0<=start<end<=c['n'] and 0<=tol<=max(c['w'],c['h'])*.2,'命中区间或容差无效')
    require(a['f']<start<=a['t']and b['f']==start and active(a),'弹道和受击时间未衔接')
    require(a.get('target',r['target'])==r['target']and b.get('target',r['target'])==r['target'],'目标编号不一致')
    errors=[]
    for f in range(start,end):
        require(active(t,f)and active(b,f),f'目标或效果在第 {f} 帧不可见')
        p=attachment(t,f,r.get('offset',[0,0]),c)
        if f==start:errors.append(close_enough(attachment(a,f,[0,0],c),p,tol,'弹道终点'))
        errors.append(close_enough(attachment(b,f,[0,0],c),p,tol,f'第 {f} 帧光核'))
    return {'max_error_px':max(errors),'frames':end-start,'target':r['target']}
def badge(doc,r,c):
    required=r['keep'];require(required,'缺少需要保留的内容')
    for key in required:require(active(find(c,key)),'名牌必要元素被隐藏 '+str(key))
    for key in r.get('remove',[]):require(not active(find(c,key)),'名牌背景仍然开启 '+str(key))
    if r.get('visual'):
        v=r['visual']
        require(v.get('outside')and v.get('inside')and v.get('frames'),'缺少名牌内部、外部或帧号')
        require(all(k in v.get('hide',[])for k in list(required)+list(r.get('remove',[]))),'隐藏层对照没有覆盖完整名牌')
    for key,txt in r.get('text',{}).items():
        l=find(c,key);require(l.get('text')==txt and active(l),'名牌文字错误 '+key)
    return {'expected_visible':len(required),'expected_hidden':len(r.get('remove',[]))}
def drive(doc,r,c):
    a,b=r['start'],r['end']
    require(0<=a<b-1<c['n'] and r.get('wheels') and r.get('belts'),'行驶区间或组件缺失')
    data=[]
    for kind in ['wheels','belts']:
        for q in r[kind]:
            l=find(c,q['layer']);prop='r' if kind=='wheels'else q.get('property','p')
            axis=q.get('axis',0);sign=q['direction']
            require(sign in (-1,1) and all(active(l,f)for f in range(a,b)),'传动图层被隐藏或方向参数不符')
            def val(f):
                x=sample(l[prop],f);return x[axis] if isinstance(x,list) else x
            delta=np.diff([val(f) for f in range(a,b)])
            if q.get('period'):
                period=float(q['period']);require(period>0,'循环周期无效')
                delta=(delta+period/2)%period-period/2
            median=float(np.median(delta))
            require(sign*median>=q.get('minimum',.1)and float(np.mean(delta*sign>0))>=q.get('moving_fraction',.65),'部件静止、反转或卡顿 '+l['name'])
            if q.get('expected_step')is not None:
                require(abs(median-q['expected_step'])<=q.get('step_tolerance',.5),'速度与行程不匹配 '+l['name'])
            if kind=='wheels' and q.get('fixed_center',True):
                drift=max(math.dist(sample(l['p'],a),sample(l['p'],f))for f in range(a,b))
                require(drift<=q.get('drift',1.5),'轮轴偏移 '+l['name'])
            data.append([l['name'],median])
    return {'median_steps':data}
def cast(doc,r,c):
    slots=r['slots'];require(len(slots)>=2,'需要独立卡位')
    selected=r['selected'];require(0<=selected<len(slots),'选中索引越界')
    keys=[]
    for sl in slots:
        ca=loc(doc,sl['card']);visible=find(c,sl['placement'])
        require(visible.get('src')==ca['id'] and active(visible),'卡槽指向错误或被隐藏')
        l=find(ca,sl['layer'])
        require(l.get('src')==sl['actor']and active(l),'人物序列与卡位不符 '+ca['id'])
        keys.append(ca['id'])
    require(len(set(keys))==len(keys),'不同卡位共用了同一个待修改合成')
    if r.get('visual'):
        require(len(r['visual'].get('inside',[]))>=len(slots)and r['visual'].get('frames'),'并排检查须包含每张卡的取样区')
    battle=find(loc(doc,r['battle']),r['battle_layer'])
    require(battle.get('src')==r.get('battle_actor',slots[selected]['actor'])and active(battle),'战场人物错配')
    for shared in r.get('same_sources',[]):
        src={find(loc(doc,cid),ln).get('src')for cid,ln in shared}
        require(len(src)==1 and None not in src,'选将和战斗角色没有使用约定的动作源')
    if 'relay' in r:
        hand=r['relay'];x=find(loc(doc,slots[selected]['card']),hand['layer'])
        require(x.get('src')==battle['src'],'接管角色不一致')
        for f in range(hand['start'],hand['end']):
            p=sample(x['p'],f-hand['time_offset']);a=hand['anchor'];o=hand['origin'];s=hand['scale']
            close_enough([o[i]+s*(p[i]-a[i])for i in (0,1)],sample(battle['p'],f),hand.get('tolerance',1.5),'出卡接管')
            close_enough([s*v for v in sample(x['s'],f-hand['time_offset'])],sample(battle['s'],f),hand.get('s_tol',1.5),'接管缩放')
    return {'unique_cards':keys,'selected':slots[selected]['actor']}
def skills(doc,r,c):
    slots=r['slots'];idx=r['selected']
    require(0<=idx<len(slots) and len(slots)>=2,'技能选择无效')
    ids=[]
    for sl in slots:
        ca=loc(doc,sl['card']);text=find(ca,sl['title_layer']);icon=find(ca,sl['icon_layer'])
        require(text.get('text')==sl['title']and active(text),'技能名称不匹配 '+sl['card'])
        require(icon.get('src')==sl['icon']and active(icon),'技能图标不匹配 '+sl['card'])
        if 'art' in sl:
            pic=find(loc(doc,sl['icon']),sl['art_layer'])
            require(pic.get('src')==sl['art']and active(pic),'画芯错误 '+sl['card'])
            if sl.get('masked',True):require(pic.get('mask'),'技能图缺圆形裁切')
        ids.append(sl.get('art',sl['icon']))
    require(len(set(ids))==len(ids),'多个技能误用同一插图')
    require(len({s['title']for s in slots})==len(slots),'不同技能卡错误地共用技能名')
    if r.get('visual'):
        images=r['visual'].get('icons',[])
        require(set(ids)=={e['asset']for e in images},'需为各卡提供与角色技能一一对应的图标取样')
    sl=slots[idx]
    require(sl['title']==r['selected_skill']==r['release_skill'],'技能名称、选中技能与施放技能不一致')
    pick=find(c,r['selected_layer']);require(pick['src']==sl['card']and active(pick,r['click']),'点击没有落到指定卡')
    if 'click_xy'in r:
        close_enough(sample(pick['p'],r['click']),r['click_xy'],r.get('click_radius',20),'选中位置')
    if 'zoom'in r:
        require(min(sample(pick['s'],r['zoom']))>min(sample(pick['s'],r['click']))and active(pick,r['zoom']),'选中卡没有放大')
    if 'release'in r:
        x=r['release'];l=find(loc(doc,x['comp']),x['layer'])
        require(active(l,x['frame'])and l.get('src')==x['source'],'施放技能的图层或帧错误')
    return {'title':sl['title'],'icons':ids}
def evaluate(doc):
    rs=[];fa=[];pending=[]
    for i,r in enumerate(doc.get('checks',[])):
        k=r['type'];require(k in CODES,'未识别的验收规则 '+k)
        tag=CODES[k]+'-'+str(i+1)
        record=dict(rule=tag,comp=r['comp'])
        try:
            c=loc(doc,r['comp'])
            record.update(metrics={'hit':hit,'badge':badge,'drive':drive,'cast':cast,'skills':skills,'joint':joint,'phases':phases}[k](doc,r,c),state='pass')
            record['picture']='pending' if r.get('visual') or k=='hit'else 'manual'
            pending.append(tag)
        except (KeyError,IndexError,TypeError,ValueError)as ex:
            record.update(state='fail',error=str(ex));fa.append([tag,str(ex)])
        rs.append(record)
    from actors import reports_for,reason
    actors=reports_for(doc)
    missing=set(CODES.values())-{CODES[r['type']]for r in doc.get('checks',[])}
    for row in actors.values():
        if row['state']=='not_declared':missing.add(row['rule'])
        if row['state']=='fail':fa.append([row['rule'],reason(row)])
    from combat import examine
    combat,_=examine(doc)
    if combat['state']=='not_declared':missing.update(combat['rules'])
    elif combat['state']=='fail':fa.append([combat['failed'],combat['error']])
    elif combat['state']=='partial':missing.add('R17')
    else:pending.extend(('R16','R17'))
    return {'rules':rs,'failures':fa,'pending':pending,'actors':actors,'combat':combat,'not_declared':sorted(missing)}

def repair(doc):
    """Only explicit and unambiguous contracts may change a candidate. Never edits the underlying AEP."""
    d=copy.deepcopy(doc);changes=[]
    from actors import repair_turns
    repair_turns(d,changes)
    from ballistics import reaim
    reaim(d,changes)
    def setv(l,k,v):
        if l.get(k)!=v:changes.append([l.get('name'),k,l.get(k),v]);l[k]=v
    for r in d.get('checks',[]):
        if not evaluate({**d,'checks':[r],'review':{}})['failures']:continue
        c=loc(d,r['comp']);kind=r['type']
        if kind=='hit':
            actor=find(c,r['target']);start=r['start'];end=r['end']
            path=[[f,*attachment(actor,f,r.get('offset',[0,0]),c)]for f in range(start,end)]
            shot=find(c,r['shot']);impact=find(c,r['effect'])
            if shot.get('combat_role')=='shot' and shot.get('volley'):continue
            require('parent'not in shot and 'parent'not in impact,'弹道或命中层由父级控制，需要单独转换到其局部坐标')
            require(keyed(shot['p']),'弹道没有位置键，需要先补出手点')
            setv(shot,'p',[p for p in shot['p']if p[0]<start]+[path[0]])
            setv(impact,'p',simplify(path,.08))
        if kind=='badge':
            for key in r.get('remove',[]):setv(find(c,key),'visible',False)
            for key in r['keep']:
                l=find(c,key)
                if not l.get('visible',True):setv(l,'visible',True)
        if kind=='drive':
            for q in r['wheels']+r['belts']:
                if 'expected_step' not in q:continue
                l=find(c,q['layer']);p=q.get('property','r'if q in r['wheels']else 'p')
                if keyed(l[p]) and len(l[p])>1 and len({tuple(v[1:]) for v in l[p]})>1:continue
                a,b=r['start'],r['end']-1;x=sample(l[p],a);v=x if isinstance(x,list)else [x]
                y=v.copy();y[q.get('axis',0)]+=q['expected_step']*(b-a)
                setv(l,p,[[a,*v],[b,*y]])
        if kind=='cast':
            for sl in r['slots']:setv(find(loc(d,sl['card']),sl['layer']),'src',sl['actor'])
        if kind=='skills':
            for sl in r['slots']:
                ca=loc(d,sl['card'])
                setv(find(ca,sl['title_layer']),'text',sl['title']);setv(find(ca,sl['icon_layer']),'src',sl['icon'])
                if 'art'in sl:setv(find(loc(d,sl['icon']),sl['art_layer']),'src',sl['art'])
    return d,changes

def scope_diff(old,new,allowed):
    def entries(d):
        return {**{'comp/'+c['id']:c for c in d['comps']},**{'asset/'+a['id']:a for a in d['assets']},
                'qa/checks':d.get('checks',[]),'qa/review':d.get('review',{}),'qa/exceptions':d.get('exceptions',[])}
    a,b=entries(old),entries(new)
    changes=sorted(k for k in a.keys()|b.keys()if a.get(k)!=b.get(k))
    return {'changed':changes,'unexpected':sorted(set(changes)-set(allowed))}
