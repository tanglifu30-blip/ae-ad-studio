"""Canonical, frame-indexed AE scene schema and scene helpers. All OUT points are exclusive."""
from core import *
from tracking import sample,simplify
import copy, math, re
from PIL import Image
from collections import Counter

def numeric(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)
def vec(v,n):return isinstance(v,(tuple,list))and len(v)==n and all(numeric(k)for k in v)
def keyed(v):return isinstance(v,list)and len(v)>0 and isinstance(v[0],list)
def properties(v,n,what):
    if keyed(v):
        require(all(vec(k,n+1)and isinstance(k[0],int)for k in v) and all(a[0]<b[0]for a,b in zip(v,v[1:])),'关键帧格式或顺序错误 '+what)
    else:require(numeric(v)if n==1 else vec(v,n),'属性维度不正确 '+what)
def box(w,h,color,xy=(0,0),radius=0):
    return dict(type='rect',xy=list(xy),size=[w,h],fill=color,radius=radius)
def circle(radius,color,xy=(0,0)):
    return dict(type='ellipse',xy=list(xy),size=[2*radius]*2,fill=color)
def circle_mask(cx,cy,r,n=72):
    return [[round(cx+r*math.cos(2*math.pi*i/n),4),round(cy+r*math.sin(2*math.pi*i/n),4)]for i in range(n)]
def resolve_assets(root,assets):
    result={}
    for record in assets:
        if isinstance(record,str):
            record=read(contained(root,'specs/source-'+name(record)+'.json'))['asset']
        a=copy.deepcopy(record)
        require(a['id']not in result,'重复素材 '+a['id'])
        a.setdefault('n',0);a.setdefault('loop',1);a.setdefault('folder','g')
        result[a['id']]=a
    return result
def media_paths(asset):
    path=asset['path'];safe_parts(path)
    suffix=Path(path).suffix.lower()
    require(suffix in ('.png','.jpg','.jpeg','.wav'),'只允许静态图片、PNG 序列和 WAV 音轨 '+path)
    if not asset['n']:return [path]
    r=re.fullmatch(r'(.*?)([0-9]+)(\.[Pp][Nn][Gg])',path)
    require(r and 1<=asset['n']<=20000,'序列命名或长度有误 '+path)
    base,digits,ext=r.groups()
    return [base+str(i).zfill(len(digits))+ext for i in range(int(digits),int(digits)+asset['n'])]
def media_check(doc,where):
    base=absolute(where);paths={};allpaths={}
    for a in doc['assets']:
        require(isinstance(a['n'],int)and 0<=a['n']<=20000 and isinstance(a['loop'],int)and 1<=a['loop']<=9999,'素材帧数或循环无效')
        for rel in media_paths(a):
            f=contained(base,rel)
            require(f.is_file(),'素材或序列缺失 '+rel)
            require(rel.casefold() not in allpaths or allpaths[rel.casefold()]==rel,'路径大小写冲突 '+rel)
            allpaths[rel.casefold()]=rel
            if f.suffix.lower()!='.wav':
                with Image.open(f)as im:
                    a.setdefault('size',list(im.size))
                    require(list(im.size)==a['size'] and im.format in ('PNG','JPEG'),'素材尺寸不一致 '+rel)
                    im.verify()
            else:
                import wave
                with wave.open(str(f),'r')as w:
                    require(w.getnframes()>0 and w.getnchannels()<=8,'无效 WAV')
            paths[rel]=sha(f)
    return paths

def layer(v,n,w,h,root=None):
    s=copy.deepcopy(v)
    t=s.get('kind')or ('src' if 'src'in s else 'text' if 'text'in s else 'shape' if 'shapes'in s else 'null')
    s.update(kind=t)
    s.setdefault('name',s.get('src',s.get('text',t)))
    s.setdefault('f',0);s.setdefault('t',n);s.setdefault('start',s['f'])
    s.setdefault('p',[w/2,h/2]);s.setdefault('s',[100,100]);s.setdefault('o',100);s.setdefault('r',0)
    s.setdefault('curve','linear');s.setdefault('label',{'src':9,'shape':10,'text':14,'null':1}.get(t,1))
    if 'track' in s:
        require(root is not None,'跟踪需要指定项目')
        record=read(contained(root,'analysis/track-'+name(s.pop('track'))+'.json'))
        require(record['reference_sha256']==read(root/'project.json')['reference_sha256'],'引用了其他参考片的轨迹')
        require(not record['require_review'] or s.pop('track_reviewed',False),'轨迹存在低置信帧，请复核或改用手工键')
        s['p']=record['keys']
    if t=='text':
        s.setdefault('font','MicrosoftYaHei-Bold');s.setdefault('font_size',40);s.setdefault('color','#FFFFFF')
    if t=='shape' and isinstance(s['shapes'],dict):s['shapes']=[s['shapes']]
    if numeric(s['s']):s['s']=[s['s'],s['s']]
    if keyed(s['s']):s['s']=[k+[k[-1]]if len(k)==2 else k for k in s['s']]
    return s

def attachment(l,fr,offset,comp=None,_visited=()):
    """Project a 2D layer-local offset from the anchor through an AE parent chain."""
    require(id(l)not in _visited,'自动跟随的父级绑定成环')
    def value(k):
        mode=l['curve'] if isinstance(l['curve'],str)else l['curve'].get(k,'linear')
        require(mode!='smooth' or not keyed(l[k]),'自动跟随需使用线性或逐帧目标轨迹，缓动请用独立定位层')
        return sample(l[k],fr,mode=='hold')
    x,y=value('p');sx,sy=value('s');a=math.radians(value('r'))
    u,v=offset[0]*sx/100,offset[1]*sy/100
    result=[round(x+u*math.cos(a)-v*math.sin(a),4),round(y+u*math.sin(a)+v*math.cos(a),4)]
    if 'parent'not in l:return result
    require(comp and type(l['parent'])is int and 0<=l['parent']<len(comp['layers']),'自动跟随需要明确的同合成父级')
    parent=comp['layers'][l['parent']]
    anchor=parent.get('a',[0,0]if parent.get('kind')in ('shape','null')else None)
    require(vec(anchor,2),'父级素材必须给出实际锚点 a，禁止猜测')
    return attachment(parent,fr,[result[k]-anchor[k]for k in (0,1)],comp,_visited+(id(l),))
def add_hits(comp,events,checks):
    lookup={x['id']:x for x in comp['layers']if x.get('id')}
    for n,e in enumerate(events):
        target=lookup.get(e['target']);actor=lookup.get(e.get('actor'));tag=name(e.get('id','hit'+str(n)))
        require(target is not None,'未找到命中目标 '+e['target'])
        start,end,life=e['launch'],e['arrive'],e.get('follow',4)
        require(0<=start<end<end+life<=comp['n'] and target['f']<=end and end+life<=target['t'],'命中或跟随区间超出目标存在时间')
        if actor:require(actor['f']<=start<actor['t'],'发射者当前不可见')
        origin=attachment(actor,start,e.get('muzzle',[0,0]),comp)if actor else e.get('origin')
        require(vec(origin,2),'缺少发射坐标或角色')
        offset=e.get('offset',[0,0]);r=e.get('radius',18);c=e.get('color','#FF783B')
        path=[[i,*attachment(target,i,offset,comp)]for i in range(end,end+life)]
        arc=e.get('arc',0)
        flight=[]
        for fr in range(start,end+1):
            u=(fr-start)/(end-start)
            x,y=[s+u*(d-s)for s,d in zip(origin,path[0][1:])]
            flight.append([fr,round(x,3),round(y-4*arc*u*(1-u),3)])
        bolt={'id':tag+'_shot','name':tag+' · 弹道','p':simplify(flight,.35),'f':start,'t':end+1,
              'shapes':[circle(r*.42,c),circle(r*.21,'#FFF4CF')],'motion':True}
        if e.get('projectile'):
            del bolt['shapes'];bolt.update(src=e['projectile'],s=e.get('scale',100))
        halo=dict(type='ellipse',size=[r*2,r*2],xy=[0,0],stroke=c,width=max(2,r*.18))
        spark={'id':tag+'_impact','name':tag+' · 跟随命中','p':simplify(path,.10),'f':end,'t':end+life,
             's':[[end,74],[end+life,150]],'o':[[end,100],[end+life,0]],'mode':'ADD',
             'shapes':[halo,box(r*2.7,r*.14,'#FFE6A1'),box(r*.14,r*2.7,'#FFE6A1'),circle(r*.36,'#FFFFFF')]}
        if e.get('impact'):
            del spark['shapes'];spark.update(src=e['impact'])
        comp['layers'] += [layer(x,comp['n'],comp['w'],comp['h'])for x in (bolt,spark)]
        checks.append(dict(type='hit',comp=comp['id'],target=e['target'],shot=bolt['id'],effect=spark['id'],start=end,end=end+life,
                  offset=offset,tolerance_px=e.get('tolerance_px',max(1,r*.18))))
def normalize(root,j,story,version):
    name(version)
    s=copy.deepcopy(story)
    require(s.get('project',j['id'])==j['id']and s.get('rate',j['rate'])==j['rate'],'时间轴来自其他项目或帧率，需先明确转换')
    w,h,n=j['width'],j['height'],j['frames']
    assets=resolve_assets(root,s.get('assets',[]))
    folders={'g':'01 原画和动作','s':'02 场景','u':'03 画面界面','w':'04 声音','x':'05 控制',**s.get('folders',{})}
    master=s.get('master','master');comps=s.get('comps',[])
    checks=copy.deepcopy(s.get('checks',[]))
    if 'layers'in s:
        require(master not in {c['id']for c in comps},'简稿与完整主合成不能并存')
        comp={'id':'world','name':'战场 · 场内坐标','layers':s['layers'],'hits':s.get('hits',[])}
        camera=s.get('camera',{})
        if 'estimate'in camera:
            motion=read(contained(root,'analysis/camera-'+name(camera.pop('estimate'))+'.json'))
            require(motion['reference_sha256']==j['reference_sha256'],'镜头来源不一致')
            require(camera.pop('reviewed',False),'先检查镜头推拉和界面干扰，再确认镜头草稿')
            camera={**motion['camera'],**camera}
        cam={'src':'world','name':'镜头 · 位置与缩放','p':[w/2,h/2],'a':[w/2,h/2],**camera}
        require(cam['src']=='world','简稿镜头必须指向场景')
        comps.extend([comp,dict(id=master,name='MASTER',layers=[cam]+s.get('hud',[]),marks=s.get('marks',[]))])
    require(any(c['id']==master for c in comps),'未定义主合成')
    main=next(c for c in comps if c['id']==master)
    if j['source_audio'] and not any(a['path'].lower().endswith('.wav')for a in assets.values()):
        require('mix'not in assets,'mix 编号已占用')
        assets['mix']=dict(id='mix',path='mix.wav',folder='w',n=0,loop=1)
        main['layers'].append(dict(src='mix',name='原声'))
    for c in comps:
        c.setdefault('w',w);c.setdefault('h',h);c.setdefault('n',n);c.setdefault('folder','s')
        c.setdefault('name',c['id']);c.setdefault('marks',[])
        c['layers']=[layer(l,c['n'],c['w'],c['h'],root)for l in c['layers']]
        add_hits(c,c.pop('hits',[]),checks)
    doc={'ver':version,'project':j['id'],'rate':j['rate'],'master':master,'comps':comps,'assets':list(assets.values()),'folders':folders,
            'checks':checks,'exceptions':s.get('exceptions',[]),'review':s.get('review',{})}
    from actors import attach_registered
    attach_registered(root,doc)
    from ballistics import expand
    expand(doc)
    from live import opt_in
    opt_in(doc)
    return doc

def structural(doc,j):
    master=doc['master'];comps=doc['comps'];assets=doc['assets']
    require(doc['project']==j['id']and doc['rate']==j['rate'],'工程与参考片不匹配')
    ids={};used=set();visiting=set();metrics=Counter();folders=doc['folders']
    for a in assets+comps:
        k=a['id'];require(re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',k) and k not in ids and k not in ('__proto__','constructor','prototype'),'重复或无效编号 '+k)
        ids[k]=a
        require(a['folder']in folders,'不存在的文件夹 '+str(a['folder']))
    require(master in ids and ids[master]in comps,'主合成不存在')
    m=ids[master]
    require((m['name'],m['w'],m['h'],m['n'])==('MASTER',j['width'],j['height'],j['frames']),'MASTER 尺寸、时长或名称错误')
    require(sum(c['name']=='MASTER' for c in comps)==1,'重名主合成')
    def visit(k):
        require(k in ids,'不存在的素材或合成 '+k)
        require(k not in visiting,'循环嵌套 '+k)
        if k in used:return
        used.add(k);c=ids[k]
        if 'layers'not in c:return
        visiting.add(k)
        require(c['layers'] and all(type(c[v])is int and c[v]>=1 for v in ['w','h','n'])and max(c['w'],c['h'])<=30000,'合成为空或尺寸错误 '+k)
        require(len({a[0]for a in c['marks']})==len(c['marks'])and all(0<=a[0]<c['n'] for a in c['marks']),'标记帧重复或越界 '+k)
        layer_ids=set()
        for i,l in enumerate(c['layers']):
            note=k+' / '+str(l['name'])
            if 'id'in l:
                require(l['id']not in layer_ids,'图层标识重复 '+note);layer_ids.add(l['id'])
            require(l['kind']in ('text','src','shape','null'),'图层类型错误 '+note)
            require(all(type(l[p])is int for p in ('f','t','start'))and 0<=l['f']<l['t']<=c['n'],'出入点错误 '+note)
            require(isinstance(l['name'],str)and 0<len(l['name'])<=240,'图层名称无效 '+note)
            if l['kind']=='src':
                visit(l['src'])
                src=ids[l['src']];duration=src['n']*src.get('loop',1)
                if l.get('remap'):
                    properties(l['remap'],1,note);require(duration and all(0<=v<duration for _,v in l['remap']),'时间重映射越界 '+note)
                elif duration and l.get('visible',True):
                    require(l['start']<=l['f']and l['t']-l['start']<=duration,'素材时长不足或需要循环 '+note)
            if l['kind']=='text':require(isinstance(l['text'],str)and l['text'].strip() and l['font_size']>0,'文字为空或字号无效 '+note)
            if l['kind']=='shape':
                require(l['shapes'],'空形状 '+note)
                for g in l['shapes']:
                    require(g.get('type')in ('rect','ellipse','path'),'形状类型错误 '+note)
                    if g['type']=='path':require(len(g['points'])>=2 and all(vec(x,2)for x in g['points']),'路径错误 '+note)
                    else:require(vec(g['size'],2),'形状尺寸错误 '+note)
                    require('stroke'in g or 'fill'in g,'形状没有描边和填色 '+note)
            if l.get('mask'):require(len(l['mask'])>=3 and all(vec(a,2)for a in l['mask']),'遮罩错误 '+note)
            if 'a'in l:require(vec(l['a'],2),'锚点错误 '+note)
            for prop,dim in [('p',2),('s',2),('o',1),('r',1)]:
                value=l[prop];properties(value,dim,note+' '+prop)
                if keyed(value):metrics['transform_keys']+=len(value)
                curve=l['curve']if isinstance(l['curve'],str)else l['curve'].get(prop,'linear')
                require(curve in ('linear','smooth','hold'),'插值方式不支持 '+note)
            seen={i};cur=l
            while 'parent'in cur:
                p=cur['parent']
                require(type(p)is int and 0<=p<len(c['layers'])and p not in seen,'父级绑定错误或成环 '+note)
                seen.add(p);cur=c['layers'][p]
            metrics[l['kind']]+=1
        visiting.remove(k)
    visit(master)
    require(used==set(ids),'存在未挂接合成或素材 '+str(sorted(set(ids)-used)[:12]))
    require(any(l.get('visible',True)and l['kind']!='null'and not ids.get(l.get('src'),{}).get('path','').lower().endswith('.wav')for l in m['layers']),'主合成没有可见图层')
    visual=[l for c in comps for l in c['layers'] if l.get('visible',True)and l['kind']in('text','shape','src')and not ids.get(l.get('src'),{}).get('path','').lower().endswith('.wav')]
    require(visual and any(l['kind']in ('text','shape')or l.get('src')in {a['id']for a in assets}for l in visual),'合成仅含控制或静音层')
    primary=[a for a in assets if not a['path'].lower().endswith('.wav')]
    if len(primary)==1 and primary[0].get('size')==[j['width'],j['height']] and primary[0]['n']>=m['n']:
        require(any(l['kind']in ('shape','text')for l in visual),'仅有全屏连续画面，需按场景和物件拆为可编辑图层')
    if j['source_audio']:
        wav=[a['id']for a in assets if a['path'].lower().endswith('.wav')]
        require(len(wav)==1 and any(l.get('src')==wav[0] and l['f']==l['start']==0 and l['t']==m['n']and l.get('visible',True)for l in m['layers']),'原声没有从主合成首帧完整接入')
    return {'comps':len(comps),'layers':sum(len(c['layers'])for c in comps),'footage':len(assets),**dict(metrics)}
