"""Generate linked, editable muzzle flashes, projectiles and parented impacts only in a plan."""
from core import require,name
from timeline import layer,box,circle,numeric,vec,attachment
from coordinates import Space,route,index_in
from armory import window,only
import copy,math

def state_at(cfg,who,f):
    track=next((r for r in cfg['tracks'] if r['id']==who),None)
    require(track is not None and track['start']<=f<track['end'],'无射手或超出持有区间 '+str(who))
    stages=[s for s in track['states'] if s['at']<=f]
    require(stages,'没有生效的武器状态')
    return stages[-1]

def curve(origin,end,start,stop,height):
    """Local scene arc, including the contact key at the exclusive OUT of the beam."""
    require(stop>start and numeric(height),'弹道持续时间或弧高错误')
    result=[]
    for t in range(start,stop+1):
        u=(t-start)/(stop-start)
        x,y=(a+(b-a)*u for a,b in zip(origin,end))
        result.append([t,round(x,4),round(y-4*height*u*(1-u),4)])
    return result

def create(doc,space,volley):
    config=doc['review']['combat']
    group=name(volley['id']);who=volley['track'];f=volley['at']
    state=state_at(config,who,f);wid=state['weapon'];spec=config['weapons'][wid]
    require(volley['weapon']==wid,group+' 与发射时手持武器不符')
    place=route(volley.get('space',[]),True)
    cid=space.ref(place)[2]['src'] if place else doc['master']
    c=space.cs[cid];ls=c['layers'];n=c['n']
    held=route(state['held']);size=spec.get('radius',14);color=spec.get('color','#FFB73A')
    require(numeric(size)and size>=3,group+' 光效尺寸过小')
    if place:require(len(held)>len(place)and space.identity(held)[:len(place)]==space.identity(place),
                     group+' 手持武器不在发射空间中')
    require(len(spec['muzzles'])==len(volley['auto']),group+' 目标数与枪口不符')
    def draw(key,kind,start,stop,art,shapes,**args):
        require(not any(l.get('id')==key for l in ls),'生成图层与项目已有标识冲突 '+key)
        body={'shapes':shapes} if art=='$shape' else {'src':art}
        # Explicit anchor-relative positions. All styling is editable in AE.
        draft=dict(id=key,f=start,t=stop,weapon=wid,combat_role=kind,volley=group,
                   name=group+' · '+{'shot':'弹道','flash':'枪口焰','impact':'受击'}[kind]+' '+key.rsplit('_',2)[-2],
                   **body,**args)
        ls.append(layer(draft,n,c['w'],c['h']))
        return list(place)+( [key] )
    record={k:volley[k]for k in ('id','track','at','weapon')}
    record['shots']=[];record['generated']=True
    for slot,(offset,aim)in enumerate(zip(spec['muzzles'],volley['auto'])):
        only(aim,'target arrive follow offset arc tolerance_px visual_tolerance_px visual_radius',group+' 命中')
        target=aim['target'];hit=aim['arrive'];life=aim.get('follow',3);end=hit+life
        require(type(life)is int and life>=1 and type(hit)is int and f<hit,group+' 命中时间错误')
        window(f,end,n,group)
        ti=index_in(c,target);body=ls[ti];bias=aim.get('offset',[0,0])
        require(vec(bias,2)and body['kind']!='null',group+' 目标部位不明或为空对象')
        anchor=body.get('a',[0,0]if body['kind']=='shape'else None)
        require(vec(anchor,2),group+' 原画或预合成目标请给出明确锚点 a')
        if place:
            require(all(space.time(place+(target,),t)==t for t in range(f,end)),group+' 自动编排层需与主时钟同步。变速请用显式弹道')
        muzzle=space.position(held,f,offset,stop=len(place))
        center=attachment(body,hit,bias,c)
        arc=aim.get('arc',spec.get('arc',0));points=curve(muzzle,center,f,hit,arc)
        prefix=group+'_'+str(slot+1)
        flash_end=f+spec.get('flash_frames',1)
        require(type(flash_end)is int and f<flash_end<=hit,group+' 枪焰时长错误')
        flashes=[[t,*space.position(held,t,offset,stop=len(place))]for t in range(f,flash_end)]
        star=[box(size*1.3,size*.24,color),box(size*.26,size*1.6,color),circle(size*.26,'#FFF4CA')]
        flash=draw(prefix+'_flash','flash',f,flash_end,spec.get('flash','$shape'),star,p=flashes if len(flashes)>1 else muzzle,mode='ADD')
        shot=draw(prefix+'_shot','shot',f,hit,spec['projectile'],[circle(size*.36,color),circle(size*.2,'#FFF6DF')],
                  p=points,target=target,arc=arc)
        ring=dict(type='ellipse',size=[size*1.65]*2,xy=[0,0],stroke=color,width=max(2,size*.2))
        fx=draw(prefix+'_impact','impact',hit,end,spec.get('impact','$shape'),
                [ring,circle(size*.42,color),box(size*2.25,size*.22,'#FFFACE'),box(size*.22,size*2.25,'#FFFACE')],
                p=[a+b for a,b in zip(anchor,bias)],parent=ti,target=target,mode='ADD',
                o=[[hit,100],[end,0]],s=[[hit,85],[end,128]])
        check=dict(type='hit',comp=cid,placement=list(place),target=target,shot=shot[-1],effect=fx[-1],
                   start=hit,end=end,offset=bias,tolerance_px=aim.get('tolerance_px',.6),
                   visual={'frames':list(range(hit,min(hit+2,end))),'tolerance_px':aim.get('visual_tolerance_px',4),
                           'radius':aim.get('visual_radius',max(12,round(size*1.6)))})
        doc['checks'].append(check)
        record['shots'].append(dict(path=shot,flash=flash,hit=target,arc=arc))
    return record

def expand(doc):
    cfg=doc.get('review',{}).get('combat')
    if not isinstance(cfg,dict)or not isinstance(cfg.get('volleys'),list):return
    pending=[(i,r)for i,r in enumerate(cfg['volleys'])if isinstance(r,dict)and 'auto'in r]
    if not pending:return
    require(cfg.get('mode','linked')=='linked','自动编排不支持分段证据模式')
    scene=Space(doc,draft=True)
    for i,row in pending:
        only(row,'id track at weapon auto space','自动发射')
        cfg['volleys'][i]=create(doc,scene,row)

def _snap(scene,path,key,anchor,aim,limit,bound):
    """Invert the parent + camera affine transform without changing any source values."""
    t,x,y=key
    base=scene.position(path,t,anchor)
    error=math.dist(base,aim)
    if error<=limit:return key
    if error>bound:return None
    x1,y1=scene.position(path,t,anchor,position_override=[x+100,y])
    x2,y2=scene.position(path,t,anchor,position_override=[x,y+100])
    a,b,c,d=x1-base[0],x2-base[0],y1-base[1],y2-base[1]
    det=a*d-b*c
    if abs(det)<1e-6:return None
    u,v=aim[0]-base[0],aim[1]-base[1]
    return [t,round(x+100*(u*d-b*v)/det,4),round(y+100*(a*v-u*c)/det,4)]

def retarget_drops(cfg,scene,log):
    if cfg.get('mode','linked')!='linked':return
    from timeline import keyed
    from coordinates import mode
    limit=cfg.get('tolerance_px',1)
    for track in cfg['tracks']:
        for stage in track['states']:
            cue=stage.get('cause',{})
            if 'counter'not in cue or 'snap_px'not in cue:continue
            match=[q for q in cfg.get('counters',[])if q['id']==cue['counter']]
            if len(match)!=1 or match[0].get('weapon')!=stage['weapon']:continue
            item=match[0];cid=item['comp'];pref=scene.prefix(cid,cue['path'])
            try:scene.prefix(cid)
            except ValueError:continue  # Never change a pickup repeated in another placement.
            path=pref+(item['drop'],);icon=pref+(item['icon'],)
            drop=scene.ref(path)[2];old=drop['p']
            if not keyed(old) or len(old)<2 or mode(drop,'p')!='linear':continue
            if drop['f']!=old[0][0] or drop['t']!=old[-1][0]+1 or drop['t']!=stage['at']:continue
            if any(scene.time(path,f)!=f for f in range(drop['f'],drop['t'])):continue
            if drop.get('src')!=scene.ref(icon)[2].get('src'):continue
            first=scene.position(icon,scene.ref(icon)[2]['t']-1,cue.get('icon_offset',[0,0]))
            last=scene.position(stage['held'],stage['at'],cue.get('grip_offset',[0,0]))
            anchor=cue.get('drop_offset',[0,0]);bound=cue['snap_px']
            a=_snap(scene,path,old[0],anchor,first,limit,bound)
            b=_snap(scene,path,old[-1],anchor,last,limit,bound)
            if a is None or b is None:continue
            updated=[a,*old[1:-1],b]
            if old!=updated:
                log.append([drop['name'],'p',old,updated])
                drop['p']=updated

def reaim(doc,log):
    """Recompute generated paths and explicitly bounded, uniquely placed pickup endpoints in a candidate."""
    cfg=doc.get('review',{}).get('combat')
    if not cfg:return
    scene=Space(doc)
    retarget_drops(cfg,scene,log)
    rules={(r['comp'],r['shot']):r for r in doc['checks']if r['type']=='hit'}
    for row in cfg['volleys']:
        if not row.get('generated'):continue
        who=row['track'];f=row['at'];stage=state_at(cfg,who,f);wid=stage['weapon']
        if wid!=row['weapon']:continue
        design=cfg['weapons'][wid]
        if len(design['muzzles'])!=len(row['shots']):continue
        for m,bolt in zip(design['muzzles'],row['shots']):
            cid,i,shot=scene.ref(bolt['path']);c=scene.cs[cid]
            r=rules.get((cid,shot.get('id')))
            if r is None or r['target']!=bolt.get('hit'):continue
            pref=route(bolt['path'])[:-1]
            target=c['layers'][index_in(c,r['target'])]
            _,_,fx=scene.ref(pref+(r['effect'],));_,_,flash=scene.ref(bolt['flash'])
            if any(l.get('volley')!=row['id']or l.get('combat_role')!=typ or l.get('weapon')!=wid
                   for l,typ in [(shot,'shot'),(fx,'impact'),(flash,'flash')]):continue
            if shot['f']!=f or shot['t']!=r['start'] or shot.get('arc')!=bolt['arc']:continue
            if 'parent'in shot or 'parent'in flash or fx.get('parent')!=index_in(c,r['target']):continue
            if flash['f']!=f or flash['t']!=f+design.get('flash_frames',1):continue
            if any(scene.time(bolt['path'],t)!=t for t in range(f,r['start']+1)):continue
            points=[[t,*scene.position(stage['held'],t,m,stop=len(pref))]for t in range(f,flash['t'])]
            dest=attachment(target,r['start'],r['offset'],c)
            anchor=target.get('a',[0,0]if target['kind']=='shape'else None)
            require(vec(anchor,2),'需要明确目标锚点')
            updates=[(shot,curve(points[0][1:],dest,f,r['start'],bolt['arc'])),
                     (flash,points if len(points)>1 else points[0][1:]),
                     (fx,[a+b for a,b in zip(anchor,r['offset'])])]
            for item,value in updates:
                if item['p']!=value:
                    log.append([item['name'],'p',item['p'],value])
                    item['p']=value
