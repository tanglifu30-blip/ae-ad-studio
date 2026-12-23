"""A small native AE worksheet for selected placements. It reads the real rig and never feeds MASTER."""
from armory import only
from coordinates import route
from live import js
from core import require
from timeline import keyed

CID='AS.LIVE.PREVIEW'
TITLE='联动预览 ｜ 只看选定路径'

def worksheet(w,config):
    only(config,'space paths start end markers','轻量预览')
    base=route(config.get('space',[]),True)
    prefix=w.scene.identity(base)if base else ()
    cid=w.scene.ref(base)[2]['src']if base else w.scene.main
    c=w.cs[cid];n=c['n']
    first=config['start'];end=config['end'];paths=config['paths']
    require(type(first)is int and type(end)is int and 0<=first<end<=n and isinstance(paths,list)and 1<=len(paths)<=128,'预览工作区或路径数量不合适')
    require(TITLE not in w.comp_names and CID not in w.cs,'预览合成名称冲突')
    require(all(isinstance(m,list)and len(m)==2 and type(m[0])is int and 0<=m[0]<n and isinstance(m[1],str)and 0<len(m[1])<=100 for m in config.get('markers',[])),'预览标记错误')
    # Each item is a placement, not a global layer ID. The same child can have distinct gates.
    items={}
    def build(path,gate=False):
        path=tuple(path);identity=w.scene.identity(path)
        require(identity[:len(prefix)]==prefix and len(identity)>len(prefix),'预览路径不在指定战场')
        if identity in items:
            require(items[identity]['gate']==gate,'预览不可同时选择整个预合成和它的子层')
            return identity
        cid,i,l=w.scene.ref(path);owner=w.cs[cid]
        require(w.comp_names[owner['name']]==1 and w.names[cid][l['name']]==1,'预览来源请使用唯一名称 '+l['name'])
        require(l.get('visible',True)and (l.get('src')in w.cs or l['kind']in ('shape','null')),'预览只链接启用的预合成、形状和轨迹层')
        require(not gate or (l.get('src')in w.cs and not l.get('remap') and l['start']==0),'预览跨合成需要 1:1 时钟')
        parent=None
        if 'parent'in l:parent=build(path[:-1]+(l['parent'],))
        elif len(identity)>len(prefix)+1:parent=build(path[:-1],True)
        lo,hi=l['f'],min(n,l['t'])
        if gate:lo,hi=0,n
        else:
            for _,_,step in w.scene.chain(path)[len(prefix):-1]:
                lo=max(lo,step['f']);hi=min(hi,step['t'])
        require(lo<hi,'预览路径无有效区间')
        ref='comp('+js(owner['name'])+').layer('+js(l['name'])+')'
        bound=w.ops.get((cid,i),{})
        fields=dict(p='position',s='scale',r='rotation',o='opacity')
        code={}
        for k,prop in fields.items():
            if gate and k=='o':continue
            if k=='p' or keyed(l[k])or k in bound.get('expr',{})or k=='s' and l['kind']=='null':
                code[k]=ref+'.transform.'+prop+';'
        if not gate and (l.get('remap')or 'tm'in bound.get('expr',{})):code['tm']=ref+'.timeRemap;'
        items[identity]=dict(cid=cid,i=i,source_index=len(owner['layers'])-i,name=l['name'],gate=gate,parent=parent,expr=code,lo=lo,hi=hi,
                             start=l['start'],source=bound.get('bank',l.get('src',''))if not gate else '',kind='null'if gate else l['kind'])
        return identity
    for path in paths:build(route(path))
    order=sorted(items)
    for k in order:
        row=items[k];row['parent']=order.index(row['parent']) if row['parent']is not None else -1
        row['name']=('定位 · 'if row['gate']else '')+row['name']
    return dict(id=CID,name=TITLE,w=c['w'],h=c['h'],n=n,start=first,end=end,items=[items[k]for k in order],marks=config.get('markers',[]))

def index_view(data,doc,view,lookup):
    rows=data['rows'];db=data['db']
    count=len(view['items']);cid=view['id']
    db[cid]=[view['name'],doc['folders']['x'],count,[]]
    for no,item in enumerate(reversed(view['items']),1):
        k=len(rows);lookup[cid,no]=k
        parent=''
        if item['parent']>=0:
            parent=str(count-item['parent'])+'  '+view['items'][item['parent']]['name']
        source=lookup[item['cid'],item['source_index']]
        p='轻量预览 · 请在来源层修改'
        rows.append([cid,no,item['name'],{'null':'控制','src':'预合成','shape':'形状'}[item['kind']],
                     item['source'],item['lo'],item['hi']-1,[],'','',parent,p])
        data['wiring'][k]=dict(roles=['预览只读映射'],controls=[],reads=[source],drives=[])
        data['wiring'].setdefault(source,dict(roles=[],controls=[],reads=[],drives=[]))['drives'].append(k)
    data['focus']=cid
