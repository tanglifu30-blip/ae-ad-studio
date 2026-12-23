"""Offline AE locator. One actual panel row per layer, independent of naming conventions and artwork."""
from core import HOME,read,write,require,Problem,contained,safe_parts,sha
from coordinates import Space,index_in,ranges,route
from timeline import keyed,vec
from rules import evaluate
import json,html,re,math

def layer_kind(l,space):
    if l['kind']!='src':return {'null':'控制','text':'文字','shape':'形状'}[l['kind']]
    if l['src']in space.cs:return '预合成'
    return '声音' if space.assets[l['src']]['path'].lower().endswith('.wav')else '原画'

def properties(l):
    keys=[label for k,label in [('p','位置'),('s','缩放'),('o','透明度'),('r','旋转'),('remap','时间重映射')]
          if keyed(l.get(k))]
    keys.extend(label for k,label in [('shapes','形状路径'),('mask','蒙版'),('text','源文本'),('effects','效果')]if l.get(k))
    if l.get('visible')is False:keys.append('已停用')
    return '、'.join(keys)

def points(space,r):
    """Only show a ring at an explicit screen point or an unambiguous projected instance."""
    visual=r.get('visual',{})
    if visual.get('points'):
        refs=visual['points']
        require(all(vec(row,3) and type(row[0])is int for row in refs),'命中采样点格式错误')
        return refs
    prefix=space.prefix(r['comp'],r.get('placement'))
    route_to=prefix+(r['target'],)
    times=visual.get('frames')
    if not times:
        times=[]
        for local in range(r['start'],min(r['start']+3,r['end'])):
            mask=space.mapped(r['comp'],local)
            while mask:
                bit=mask&-mask;f=bit.bit_length()-1;mask^=bit
                if space.live(route_to,f) and abs(space.time(route_to,f)-local)<.0001:times.append(f)
    return [[f,*space.position(route_to,f,r.get('offset',[0,0]))]for f in sorted(times)]

def dataset(j,doc,native,report=None):
    space=Space(doc);spans=space.exposures();cs=space.cs;main=space.main
    rows=[];db={};lookup={}
    for cid in space.order:
        c=cs[cid];ls=c['layers'];size=len(ls)
        db[cid]=[c['name'],'项目根目录'if cid==main else doc['folders'][c['folder']],size,sorted(space.parents[cid])]
        for num,l in enumerate(reversed(ls),1):
            parent=''
            if 'parent'in l:parent=str(size-l['parent'])+'  '+ls[l['parent']]['name']
            lookup[cid,num]=len(rows)
            rows.append([cid,num,l['name'],layer_kind(l,space),l.get('src',''),l['f'],l['t']-1,
                         ranges(spans[cid,size-num]),l.get('id',''),l.get('text',''),parent,properties(l)])
    from live_index import append_banks,connect
    plan=append_banks(doc,native,space,spans,db,rows,lookup)
    marks=sorted(cs[main]['marks'])
    if not marks or marks[0][0]!=0:marks.insert(0,[0,'开场'])
    data=dict(db=db,rows=rows,assets={k:v.get('name')or k for k,v in space.assets.items()},
              marks=marks,master=main,version=doc['ver'],fps=j['fps'],rate=j['rate'],n=j['frames'],
              w=j['width'],h=j['height'],events=[],bookmarks=[],unlocated=[],switches=[],shots=[],meters=[],
              aep=native['original_sha256'])
    def row_id(cid,k):return lookup[cid,len(cs[cid]['layers'])-index_in(cs[cid],k)]
    def refs(items):
        out=[]
        for label,cid,num,f in items:
            require((cid,num)in lookup and type(f)is int and 0<=f<space.n,'关联层或定位帧错误')
            out.append([lookup[cid,num],f,label])
        return out
    report=report or evaluate(doc)
    require(not report['failures'],'先解决结构问题再生成索引')
    combat=report.get('combat',{})
    shot_hub={}
    if combat.get('state')in ('pass','partial'):
        data['coverage']=combat['hit_coverage']
        owners={t['id']:space.ref(t['actor'])[2]['name']for t in doc['review']['combat']['tracks']}
        launches={(e['track'],e['frame']):e for e in combat['fire']['events']}
        for r in combat['loadout']['equipped']:
            bundle=refs(r['refs']);gun=rows[bundle[0][0]][2]
            if r['first']is not None:
                first=launches[r['track'],r['first']]
                bundle.extend([i,f,'首发 '+kind[3:]]for i,f,kind in refs(first['refs'])if kind.startswith('弹道 '))
            data['switches'].append([r['start'],owners[r['track']]+' / '+gun,bundle])
        for e in combat['fire']['events']:
            rel=refs(e['refs']);key=owners[e['track']]+' / '+rows[rel[1][0]][2]+' · '+e['id']
            data['shots'].append([e['frame'],key,rel])
            for shot in e['shots']:
                lineage=refs(shot.get('refs',[]))
                for num,frame,kind in lineage:
                    if kind=='受击':shot_hub[num,frame]=lineage
        for counter in doc['review']['combat'].get('counters',[]):
            cid=counter['comp']
            for start,k,val in counter['values']:
                at=space.mapped(cid,start)
                if not at:continue
                f=(at&-at).bit_length()-1
                keys=[[row_id(cid,k),f,'读数']]
                for other,label in [('barrel','耐久'),('icon','武器'),('break','破碎'),('drop','拾取')]:
                    if other in counter:
                        i=row_id(cid,counter[other])
                        run=rows[i][7]
                        if run:keys.append([i,f if other in ('barrel','icon')else run[0],label])
                data['meters'].append([f,cs[cid]['name']+' · '+str(val),keys])
        for k in ('switches','shots','meters'):data[k].sort(key=lambda e:(e[0],e[1]))
    for r in doc.get('checks',[]):
        if r['type']!='hit':continue
        cid=r['comp'];label=str(r['target'])
        try:
            coords=points(space,r)
            valid=[q for q in coords if 0<=q[0]<space.n and 0<=q[1]<j['width'] and 0<=q[2]<j['height']]
        except (Problem,KeyError,TypeError,IndexError):
            valid=[]
        if not valid:
            data['unlocated'].append([cid,label,r['start']]);continue
        valid.sort(key=lambda q:q[0])
        f=valid[0][0];key=row_id(cid,r['effect']);bolt=row_id(cid,r['shot'])
        run=rows[bolt][7]
        rel=[[key,f,'受击'],[row_id(cid,r['target']),f,'目标'],[bolt,run[0] if run else f,'弹道']]
        for row in shot_hub.get((key,f),[]):
            if row[0]not in {q[0]for q in rel}:rel.append(row)
        data['events'].append([f,label,cid,valid,rel])
    data['events'].sort(key=lambda e:(e[0],e[1],e[2]))
    bookmarks=doc.get('review',{}).get('bookmarks',[])
    require(isinstance(bookmarks,list),'bookmarks 应为数组')
    for item in bookmarks:
        cid=item['comp'];idx=row_id(cid,item['layer']);title=item['label']
        require(isinstance(title,str)and title.strip(),'书签缺少名称')
        run=rows[idx][7];f=item.get('frame',run[0]if run else None)
        require(type(f)is int and 0<=f<space.n and spans[cid,len(cs[cid]['layers'])-rows[idx][1]]>>f&1,'书签不在主片可用范围 '+title)
        data['bookmarks'].append([f,title,[[idx,f,'书签']]])
    connect(data,doc,plan,lookup,space)
    if plan and 'focus'in plan:
        from live_focus import index_view
        index_view(data,doc,plan['focus'],lookup)
    require(len(rows)==native['layers'] and len(db)==native['comps'],'索引中的图层或合成总数与原生复开不一致')
    return data

def generate(path,j,doc,native,report,base='./',overview='../',*,standalone=False):
    data=dataset(j,doc,native,report)
    body=(HOME/'templates/layers.html').read_text('utf8')
    if standalone:
        body=re.sub(r'<nav>.*?</nav>', '<nav><a href="@@UP@@使用说明.md">联动说明</a></nav>',body)
    safe=json.dumps(data,ensure_ascii=True,separators=(',',':'),allow_nan=False).replace('<',r'\u003c').replace('>',r'\u003e').replace('&',r'\u0026')
    h,w,n=j['height'],j['width'],j['frames']
    fields=dict(DATA=safe,TITLE=html.escape(j.get('title')or 'AE 工程'),VERSION=html.escape(doc['ver']),
                BASE=html.escape(base),UP=html.escape(overview),MAX=str(n-1),N=str(n),H=str(h),W=str(w),
                FPS=str(round(j['fps'],4)))
    body=re.sub(r'@@([A-Z]+)@@',lambda m:fields[m[1]],body)
    write(path,body,new=True)
    # Verify serialized JSON as seen by a browser, not just the in-memory data.
    match=re.search(r'<script id="payload" type="application/json">(.*?)</script>',path.read_text('utf8'),re.S)
    require(match and json.loads(match[1])==json.loads(safe),'图层索引保存或编码异常')
    keys=('rows','db','events','shots','switches','meters','bookmarks','unlocated')
    return dict(version=doc['ver'],aep_sha256=data['aep'],index_sha256=sha(path),
                **{k:len(data[k]) for k in keys},coverage=data.get('coverage','not_declared'))

def export(where,ver,rules=None,out=None):
    from engagement import load_case
    from lifecycle import verified
    root,j,d,doc,seal,pack=load_case(where,ver,rules)
    label=out or (ver+'-图层索引.html')
    require(len(safe_parts(label))==1 and label.lower().endswith('.html'),'须使用 analysis 内的新 HTML 文件名')
    path=contained(root,'analysis/'+label)
    overview='../versions/'+ver+'/'
    result=generate(path,j,doc,read(d/'build.json')['native'],evaluate(doc),overview+'Preview/',overview)
    require(verified(root,j,ver)['key']==seal['key'],'生成期间工程变化')
    return dict(result,file=str(path),unchanged=True,seal=seal['key'])
