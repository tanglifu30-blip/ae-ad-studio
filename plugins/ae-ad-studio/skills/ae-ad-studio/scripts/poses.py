"""Independent rendered orientation evidence. Compare both projections of the same original pixels.
No sprite edits, mask extraction, image writes, or use of the reference's enemy silhouettes.
"""
from core import *
from timeline import attachment,keyed,media_paths
from turns import value,curve
from analysis import frames
import numpy as np
import cv2 as cv
from collections import Counter,defaultdict
from functools import lru_cache

I=(1.,0.,0.,0.,1.,0.)
def compose(a,b):
    m,n,x,p,q,y=a;u,v,r,w,z,t=b
    return (m*u+n*w,m*v+n*z,m*r+n*t+x,p*u+q*w,p*v+q*z,p*r+q*t+y)

def transform(c,l,f,dims):
    """Source pixels to comp coordinates, including nested parents. Smooth keys are not guessed."""
    x,y=attachment(l,f,[0,0],c)
    ax,ay=l.get('a',(dims[0]/2,dims[1]/2))
    u,v=attachment(l,f,[100,0],c)
    w,z=attachment(l,f,[0,100],c)
    u,v,w,z=(u-x)/100,(v-y)/100,(w-x)/100,(z-y)/100
    return (u,w,x-u*ax-w*ay,v,z,y-v*ax-z*ay)

def make_reader(root,assets):
    paths={k:media_paths(a)for k,a in assets.items()}
    @lru_cache(maxsize=512)
    def read_points(key,frame,edge):
        file=contained(root,paths[key][frame])
        raw=cv.imdecode(np.fromfile(file,dtype=np.uint8),cv.IMREAD_UNCHANGED)
        if raw is None or raw.ndim!=3 or raw.shape[2]!=4 or raw.dtype!=np.uint8:return None
        lum=cv.cvtColor(raw[:,:,:3],cv.COLOR_BGR2GRAY)
        # A fading cel can leave only a few opaque glints on a sword. They cannot stand for its pose.
        alpha=raw[:,:,3]
        interior=(alpha==255).astype(np.uint8)
        if interior.sum()<.18*np.count_nonzero(alpha>16):return None
        yy,xx=np.where(cv.erode(interior,np.ones((edge,edge),np.uint8)))
        if len(xx)<72:return None
        n=max(1,round(len(xx)/960))
        xx=xx[::n];yy=yy[::n]
        reference=lum[yy,xx].astype('float32')
        if reference.std()<7:return None
        return np.float32(xx+.5),np.float32(yy+.5),reference
    return read_points

def score(gray,pts,normal,other):
    """Both hypotheses must be in frame. A flat or tiny patch cannot establish orientation."""
    if pts is None:return
    x,y,truth=pts
    xx=np.stack([t[0]*x+t[1]*y+t[2]-.5 for t in (normal,other)]).astype(np.float32)
    yy=np.stack([t[3]*x+t[4]*y+t[5]-.5 for t in (normal,other)]).astype(np.float32)
    h,w=gray.shape
    in_frame=((xx>=1)&(xx<w-2)&(yy>=1)&(yy<h-2)).all(0)
    if in_frame.sum()<max(60,len(x)*.87):return
    xx=xx[:,in_frame];yy=yy[:,in_frame];target=truth[in_frame]
    if min(np.ptp(xx[0]),np.ptp(yy[0]))<8 or np.median(np.abs(xx[0]-xx[1])+np.abs(yy[0]-yy[1]))<4:return
    target=target-target.mean()
    denom=np.linalg.norm(target)
    if denom<1:return
    raw=cv.remap(gray,xx,yy,cv.INTER_LINEAR).astype('float32')
    raw-=raw.mean(axis=1,keepdims=True)
    scores=(raw@(target/denom))/np.maximum(np.linalg.norm(raw,axis=1),1)
    return [round(float(a),4)for a in scores]

def scan(doc,root,film,scene=None,*,first=0,end=None,one=None):
    cfg=doc['review']['facing']
    comp={c['id']:c for c in doc['comps']}
    scene=scene or doc['master'];target=comp[scene]
    end=target['n']if end is None else end
    require(0<=first<end<=target['n'],'画面检查区间越界')
    assets={a['id']:a for a in doc['assets']if a['n']}
    sources=set(cfg['native'])
    read_points=make_reader(root,assets)
    totals=Counter();weak=Counter();clear=Counter();hits=Counter()
    examples={};flags=[];unclear=defaultdict(set);anomaly=set();observed=set()
    @lru_cache(None)
    def relevant(cid):
        return tuple((i,l)for i,l in enumerate(comp[cid]['layers'])if l.get('src') in comp and
                     (l['src']in sources or relevant(l['src'])))
    def draw_body(l,f,body,path,c,post):
        side='right' if (cfg['native'][body]=='right')==(value(l,'s',f+l['start'])[0]>0) else'left'
        k=body+'/'+side
        observed.add(k)
        if len(unclear[k])<4:unclear[k].add(tick)
        native=comp[body]
        candidates=[r for r in native['layers']if r.get('src')in assets and r['f']<=f<r['t']and r.get('visible',True)]
        if len(candidates)!=1:
            weak['not_single_png_sequence']+=1
            return
        img=candidates[0];asset=assets[img['src']]
        if img.get('remap')or img.get('effects')or img.get('mask')or img.get('motion')or value(img,'o',f)!=100:
            weak['processed_inner_layer']+=1
            return
        anchor=transform(native,img,f,asset['size'])
        origin=l.get('a',[native['w']/2,native['h']/2])
        rect=( -1.,0.,2*origin[0],0.,1.,0.)
        good=compose(post,anchor)
        alt=compose(post,compose(rect,anchor))
        abs_scale=min(math.hypot(good[0],good[3]),math.hypot(good[1],good[4]))
        if abs_scale<.02:weak['tiny']+=1;return
        frame=(f-img['start'])%asset['n']
        pts=read_points(img['src'],frame,min(31,max(3,int(1.25/abs_scale)|1)))
        scores=score(gray,pts,good,alt)
        if not scores:
            weak['out_of_frame_tiny_or_low_texture']+=1
            return
        totals[k]+=1
        match,reverse=scores
        rec=dict(frame=tick,comp=c['id'],body=path,source=body,side=side,match=match,reverse=reverse)
        if match>=.55 and match-reverse>=.22:
            clear[k]+=1;hits[(c['id'],path)]+=1
            if k not in examples or match>examples[k]['match']:examples[k]=rec
        elif reverse>=.56 and reverse-match>=.23:
            flags.append(rec);anomaly.add(tick)
        else:
            weak['occlusion_or_low_margin']+=1
            if len(unclear[k])<4:unclear[k].add(tick)
    def visit(cid,f,post):
        c=comp[cid]
        for i,l in relevant(cid):
            if one is not None and cid==scene and i!=one:continue
            if not l['f']<=f<l['t']or not l.get('visible',True):continue
            child=l['src'];sub=comp[child]
            if l.get('remap')or any(curve(l,k)=='smooth'and keyed(l[k]) for k in ('p','s','r','o')):
                weak['nonlinear_or_remapped']+=1;continue
            if value(l,'o',f)<50:weak['low_opacity']+=1;continue
            try:
                mat=compose(post,transform(c,l,f,[sub['w'],sub['h']]))
                g=f-l['start']
                if child in sources:draw_body(l,g,child,l.get('id',i),c,mat)
                else:visit(child,g,mat)
            except Problem:
                weak['unsupported_parent']+=1
    n=0
    for tick,image in enumerate(frames(film),first):
        require(image.shape[:2]==(target['h'],target['w']),'测量画幅与合成不符 '+scene)
        n+=1;gray=cv.cvtColor(image,cv.COLOR_BGR2GRAY)
        visit(scene,tick,I)
    require(n==end-first,'测量视频没有覆盖指定区间 '+scene)
    missing=sorted(observed-set(clear))
    for k in missing:anomaly.update(unclear[k])
    # Single-frame correlations can be caused by another passing face. Never auto-flip on pixel evidence.
    return dict(scene=scene,frames=n,clear=sum(clear.values()),measured=sum(totals.values()),instances=len(hits),
                coverage=dict(clear),unconfirmed=missing,contrary=len(flags),flags=flags,alerts=sorted(anomaly),
                skipped=dict(weak),examples=examples,state='manual' if flags or missing or not clear else 'pass',
                scope='统计仅覆盖清晰可测的原帧内部点。镜像得分异常需查看相邻帧与独立队列，不据此改图。')

def opportunities(doc):
    """Use the checked key spans, even when every occurrence is hidden in the master."""
    from turns import compute,tag,direction
    inst=[];report=compute(doc,collect=inst)
    require(report['state']=='pass','朝向结构尚未通过，不可用单渲掩盖反向键')
    by={c['id']:c for c in doc['comps']}
    spans=defaultdict(list)
    for r in inst:
        c=by[r['comp']];l=c['layers'][r['index']]
        sign=direction(doc['review']['facing']['native'][r['src']])
        for i,(a,mirror)in enumerate(r['keys']):
            key=r['src']+'/'+tag(sign*mirror)
            b=(r['keys'][i+1][0] if i+1<len(r['keys'])else l['t'])
            choices=spans[key]
            for f in range(a,b):
                if value(l,'o',f)<50:continue
                x,y=attachment(l,f,[0,0],c)
                margin=min(x,c['w']-x,y,c['h']-y)
                if margin<1:continue
                # Prefer well-contained positions and the first few frames of an exit.
                size=min(8,b-f)
                choices.append((size,min(margin,128),-f,r['comp'],r['index']))
                if size==8 and margin>=128:break
    return {key:max(options)if options else None for key,options in spans.items()}

def separate(doc,j,aep,work,comp,windows,wanted):
    """Expose the actual saved AE body with its original timing and parent chain in a disposable copy."""
    from vision import hidden_copy
    from ae_host import render
    out=[]
    for k,key in enumerate(sorted(wanted)):
        window=windows.get(key)
        if not window:continue
        size,_,neg,cid,index=window;first=-neg;end=first+size
        c=comp[cid]
        if sum(item['name']==c['name']for item in comp.values())!=1:continue
        d=work/('solo'+str(k));d.mkdir()
        hide=[(cid,i)for i,l in enumerate(c['layers'])if i!=index and l['kind']!='null' and l.get('visible',True)]
        source=hidden_copy(work,aep,d,hide)if hide else aep
        clip=render(work,source,d/'test.mp4',{**j,'frames':c['n'],'width':c['w'],'height':c['h']},first,end,c['name'])
        row=scan(doc,aep.parent/'Media',clip,cid,first=first,end=end,one=index)
        require(set(row['coverage'])<={key},'隔离试验超出指定角色或方向')
        out.append(dict(row,sha256=sha(clip),key=key,ae_layer=len(c['layers'])-index,
                        range=[first,end],hidden_count=len(hide),scope='临时副本独显，其他可见图层关闭。不能据此认定主片无遮挡。'))
    return out

def rendered(doc,j,folder,aep,work,delivered):
    from ae_host import render
    comp={c['id']:c for c in doc['comps']}
    master=doc['master']
    scenes=[master]+doc['review']['facing'].get('isolated',[])
    results=[];hits=Counter()
    for i,scene in enumerate(scenes):
        c=comp[scene]
        if delivered and i==0:clip=folder/'Preview/成片.mp4'
        else:
            require(sum(x['name']==c['name'] for x in doc['comps'])==1,'待单渲的合成重名')
            clip=render(work,aep,work/('actors-'+str(i)+'.mp4'),{**j,'frames':c['n']},0,c['n'],c['name'])
        r=scan(doc,aep.parent/'Media',clip,scene)
        r['sha256']=sha(clip);results.append(r);hits.update(r['coverage'])
    windows=opportunities(doc)
    missing=set(windows)-set(hits)
    extra=separate(doc,j,aep,work,comp,windows,missing)
    for row in extra:hits.update(row['coverage'])
    count=sum(r['contrary']for r in results+extra)
    unknown=sorted(set(doc['review']['facing']['native'])-{k.split('/')[0]for k in hits})
    lack=sorted(set(windows)-set(hits))
    return dict(state='manual'if count or unknown or lack or not hits else 'pass',scenes=results,clear=sum(hits.values()),
                expected_groups=sorted(windows),master_gaps=sorted(set(windows)-set(results[0]['coverage'])),
                isolated=extra,unconfirmed=lack,contrary=count,coverage=dict(hits),unmeasured_sources=unknown,
                scope='按实际使用的动作与朝向组合统计。主片、队列和独显分开记录，独显不抵消任何反向疑点。')

