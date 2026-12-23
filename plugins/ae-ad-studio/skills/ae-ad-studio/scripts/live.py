"""Compile native AE-only motion links. The plan accepts data, never expression source."""
from collections import Counter
import json
from core import require
from coordinates import Space,index_in,mode
from timeline import attachment,keyed,numeric
from turns import _index,direction
from armory import only

def js(v):
    # All interpolated names, vectors and numbers are JSON literals, including awkward layer names.
    return json.dumps(v,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('\u2028','\\u2028').replace('\u2029','\\u2029')

def opt_in(doc):
    """Mark only new builds. A sealed pre-0.6 source must remain reopenable as authored."""
    review=doc.get('review',{})
    if 'facing'in review or ('combat'in review and isinstance(review['combat'],dict) and review['combat'].get('mode','linked')=='linked'):
        review.setdefault('live',{})

class Writer:
    def __init__(self,doc):
        self.scene=Space(doc)
        self.cs=self.scene.cs
        self.doc=doc
        self.ops={}
        self.stats=Counter(controls=0,expressions=0)
        self.banks={}
        self.drills={}
        self.comp_names=Counter(c['name'] for c in self.cs.values())
        self.names={cid:Counter(l['name']for l in c['layers'])for cid,c in self.cs.items()}
    def key(self,cid,k):
        require(cid in self.cs,'联动合成不存在 '+str(cid))
        return (cid,index_in(self.cs[cid],k))
    def path(self,path):
        return self.scene.ref(path)[:2]
    def row(self,k):
        return self.cs[k[0]]['layers'][k[1]]
    def data(self,k):
        if k not in self.ops:
            cid,i=k;c=self.cs[cid];s=self.row(k)
            self.ops[k]=dict(cid=cid,i=i,name=s['name'],n=len(c['layers']),orig=[s['f'],s['t']],
                             inputs=[],controls=[],expr={},roles=[])
        return self.ops[k]
    def reference(self,owner,k):
        if k==owner:return 'thisLayer'
        c=self.cs[k[0]];s=self.row(k)
        same=owner[0]==k[0]
        require(same or self.comp_names[c['name']]==1,'跨合成引用时合成名须唯一 '+c['name'])
        require(self.names[k[0]][s['name']]==1,'表达式引用的图层名须唯一 '+k[0]+' / '+s['name'])
        dest=self.data(owner)['inputs']
        if list(k)not in dest:dest.append(list(k))
        prefix='thisComp'if same else 'comp('+js(c['name'])+')'
        return prefix+'.layer('+js(s['name'])+')'
    def control(self,k,name,kind,values,hold=False):
        d=self.data(k)
        v=dict(name=name,kind=kind,values=values,hold=hold)
        for row in d['controls']:
            if row['name']==name:
                require(row==v,'同名控制不一致 '+name);return
        d['controls'].append(v)
        self.stats['controls']+=1
    def expr(self,k,field,role,code):
        require(field in ('p','s','o','r','tm','gate'),'不支持的表达式属性')
        d=self.data(k)
        code='// AE Ad Studio 0.6 | '+role+'\n'+code
        require(field not in d['expr']or d['expr'][field]==code,'图层有多项指令冲突 '+str(k)+field)
        require(len(code.encode('utf8'))<30000,'联动表达式过长，请分段或改用定位点')
        if field not in d['expr']:self.stats['expressions']+=1
        d['expr'][field]=code
        if role not in d['roles']:d['roles'].append(role)
    def extend(self,k,lo,hi):
        s=self.row(k)
        require(0<=lo<hi<=self.cs[k[0]]['n'],'换装轨道超出合成范围')
        if lo<s['f'] or hi>s['t']:
            d=self.data(k);d['trim']=[min(lo,s['f']),max(hi,s['t'])]
    def trial(self,kind,group,source,watch,at,**details):
        # Verify one representative per relationship after reopening, only on the discardable edit proof.
        key=(kind,group)
        if key not in self.drills:
            self.drills[key]=dict(kind=kind,source=source,watch=watch,at=at,**details)
    def emit(self):
        self.stats.update(bound_layers=len(self.ops),banks=len(self.banks))
        return dict(items=list(self.ops.values()),banks=list(self.banks.values()),summary=dict(self.stats),drills=list(self.drills.values()))

def _protect_children(w,k):
    """A child fixed to a mirrored rig keeps its offset and readable handedness."""
    cid,i=k
    for j,l in enumerate(w.cs[cid]['layers']):
        if l.get('parent')!=i:continue
        if (cid,j) in w.linked_impacts:continue
        # The parent imports the sign into its children. Cancel the sign in local space only.
        child=(cid,j)
        w.expr(child,'s','附属保持正向','parent.scale[0]<0 ? [-value[0],value[1]] : value;')
        w.expr(child,'p','附属不交换左右','parent.scale[0]<0 ? [2*parent.anchorPoint[0]-value[0],value[1]] : value;')
        if l['r']!=0:w.expr(child,'r','附属角度','parent.scale[0]<0 ? -value : value;')
        w.stats['protected_children']+=1

def _turn(w,k,native,eps,*,initial=None,depth=False,raw=None):
    l=w.row(k);cid=k[0];c=w.cs[cid];start=l['f']
    # A positive route parent counts, an ancestor camera in another comp never does.
    parent='hasParent ? parent.toComp(q,t)[0] : q[0]' if 'parent'in l else 'q[0]'
    stationary=not keyed(l['p'])and 'parent'not in l
    base='';extra=''
    if depth and not stationary:
        require('parent'not in l and mode(l,'p')in ('linear','hold'),'纵深透视基线需要独立的线性或保持路线')
        w.control(k,'原始透视路线','point',l['p'],mode(l,'p')=='hold')
        base='var refX=effect("原始透视路线")(1);\n'
        extra='-refX.valueAtTime(t)[0]'
    if raw is not None:
        from timeline import sample
        residual=[[f,round(sample(raw,f)[0]-attachment(l,f,[0,0],c)[0],6)]for f in range(start,l['t'])]
        if any(abs(x[1])>1e-6 for x in residual):
            w.control(k,'原轨迹精度补偿','slider',residual)
            extra='+effect("原轨迹精度补偿")(1).valueAtTime(t)'
    code=base+'''var dt=thisComp.frameDuration, lo=Math.round(inPoint/dt), hi=Math.round(outPoint/dt)-1;
var f=Math.max(lo,Math.min(hi,Math.floor(time/dt+0.0001)));
var side=@auth, e=@eps;
function X(i){var t=i*dt,q=position.valueAtTime(t);return (@parent)@extra;}
@loop
[Math.abs(value[0])*side*@auth,value[1]];'''
    # Read actual frame displacement, even on a HOLD step. On rests, stop at the nearest
    # earlier motion. For untouched depth paths avoid scanning the entire history.
    loop='''var x=X(f);
if(f==lo && hi>lo){var first=X(lo+1)-x;if(Math.abs(first)>e)side=first>0?1:-1;}
for(var i=f;i>lo;i--){
  var p=X(i-1),move=x-p;
  if(Math.abs(move)>e){side=move>0?1:-1;break;}
  @fast
  x=p;
}'''
    if initial is not None:
        code=code.replace('var side=@auth','var side='+js(initial))
        loop=loop.replace('if(f==lo && hi>lo){var first=X(lo+1)-x;if(Math.abs(first)>e)side=first>0?1:-1;}','')
    elif not depth:
        loop=loop.replace('if(f==lo && hi>lo){var first=X(lo+1)-x;','if(hi>lo){var first=X(lo+1)-X(lo);')
    if stationary:loop='if(position.numKeys>1){\n'+loop+'\n}'
    fast=''
    if depth and not stationary:
        # Two neutral frames alone do not prove the actor never moved. A designer may have
        # returned to the exact perspective line. Keep the last sign until the next move.
        # The test reads only key data. Evaluate it at one constant time. AE invalidates
        # the cached result when a designer changes position data, including existing keys.
        w.control(k,'路线变更（自动）','check',0)
        w.expr(k,'gate','原始路线对比','''posterizeTime(0);
var p=transform.position, refX=effect("原始透视路线")(1);
var changed=p.numKeys!==refX.numKeys,n=p.numKeys;
for(var j=1;!changed&&j<=n;j++){
  var a=p.key(j),b=refX.key(j);
  changed=Math.abs(a.time-b.time)>.00001 || Math.abs(a.value[0]-b.value[0])>.002 || Math.abs(a.value[1]-b.value[1])>.002;
}
changed?1:0;''')
        fast='if(i===f && Math.abs(x)<=e && Math.abs(p)<=e && effect("路线变更（自动）")(1).valueAtTime(0)<.5)break;'
    loop=loop.replace('@fast',fast)
    code=code.replace('@loop',loop).replace('@eps',js(eps)).replace('@auth',js(native)).replace('@parent',parent).replace('@extra',extra)
    if depth and not stationary:
        # A scalar slider and an AE spatial curve can differ by a fraction of a pixel.
        # Calibrate with the identical two-dimensional spatial path. Remove only subpixel drift.
        code=code.replace('return (q[0])-refX.valueAtTime(t)[0];',
                          'var x=q[0]-refX.valueAtTime(t)[0];return Math.abs(x)<0.05?0:x;')
    w.expr(k,'s','透视内横移转身'if depth else '自动朝向',code)
    if l['t']-start>=2:
        w.trial('turn',(cid,native,depth,'parent'in l),k,k,start+1,native=native)
    w.stats['facing']+=1

def turns(w,opts):
    review=w.doc.get('review',{})
    if 'facing'in review:
        comps,native,objects,params,exits,eps=_index(w.doc)
        for k,(c,l)in objects.items():
            spec=params.get(k,{});side=native[l['src']]
            if l['src'] in exits:
                prev=w.key(*spec['inherit']);old=w.row(prev);at=old['t']
                source=w.reference(k,prev)
                sign=native[old['src']]*side
                w.expr(k,'s','继承离场朝向','var m='+source+';\nvar s=m.scale.valueAtTime(m.outPoint-thisComp.frameDuration)[0];\n[Math.abs(value[0])*(s<0?-1:1)*'+js(sign)+',value[1]];')
                orig=attachment(old,at,[0,0],comps[prev[0]])
                w.expr(k,'p','继承离场位置','var m='+source+';var t=m.outPoint;\nvar delta=m.toComp(m.anchorPoint.valueAtTime(t),t)-'+js(orig)+';\nvalue+(hasParent ? parent.fromCompVec(delta) : delta);')
                w.stats['exits']+=1
            else:
                _turn(w,k,side,eps,initial=direction(spec['initial'])if 'initial'in spec else None,raw=spec.get('route'))
            _protect_children(w,k)
    for row in opts.get('directions',[]):
        only(row,'comp body native depth mirror_children epsilon','表达式朝向')
        k=w.key(row['comp'],row['body']);l=w.row(k)
        require(l['kind']=='null' or l.get('src')in w.cs,'自动转向只能放在角色预合成或独立轨迹，不能修改原序列')
        eps=row.get('epsilon',.005)
        require(numeric(eps) and 0<=eps<=.05 and all(type(row.get(f,False))is bool for f in ('depth','mirror_children')),'不支持的朝向容差或类型')
        _turn(w,k,direction(row['native']),eps,depth=row.get('depth',False))
        if not row.get('mirror_children'):_protect_children(w,k)

def compile_live(doc,options=None):
    review=doc.get('review',{})
    if options is None:
        if 'live'not in review:return None
        options=review['live']
    only(options,'directions segments ground focus formations','原生表达式参数')
    w=Writer(doc);w.linked_impacts=set()
    if 'combat'in review:
        from live_fire import bind
        bind(w,review['combat'],options)
    else:require(not set(options)&{'segments','ground'},'没有战斗规则，不能绑定弹道')
    turns(w,options)
    require(w.ops,'没有可以联动的对象')
    plan=w.emit()
    if 'formations'in options:
        from live_formation import formations
        plan['formations']=formations(w,options['formations'])
    if 'focus'in options:
        from live_focus import worksheet
        plan['focus']=worksheet(w,options['focus'])
    return plan
