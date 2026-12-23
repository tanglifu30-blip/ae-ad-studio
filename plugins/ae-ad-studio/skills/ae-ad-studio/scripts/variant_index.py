"""Portable, local comparison player with actual layer indices per selected AE composition."""
import argparse,html,json,base64,re
from pathlib import Path
from core import *
from creative_bridge import join
from coordinates import Space,ranges
from layer_index import layer_kind,properties
def preview(still_at,media):
    thumb=ff('-ss',format(float(still_at),'.6f'),'-i',media,'-frames:v',1,'-an','-vf','scale=144:-2:flags=lanczos','-q:v',3,'-c:v','mjpeg','-f','image2pipe','-',binary=True)
    require(thumb.startswith(b'\xff\xd8'),'封面提取失败')
    return 'data:image/jpeg;base64,'+base64.b64encode(thumb).decode('ascii')
def player(baseline,pfile,sfile,audit,located,output):
    out=absolute(output)
    require(out.suffix.lower()=='.html' and not out.exists(),'审片页应输出到新 HTML')
    base=read(baseline/'source.json');j=read(baseline/'project.json')
    plan=read(pfile);spec=read(sfile);receipt=read(audit);loc=read(located)
    require(sha(sfile)==receipt['spec'] and sha(pfile)==receipt['plan']==spec['plan_sha256'],'分镜、时间轴与 AEP 不匹配')
    aep=contained(out.parent,loc['aep'])
    require(sha(aep)==receipt['aep'],'需要以当前的 AEP 生成索引')
    doc=join(spec,plan,base,j)
    all_comps=doc['comps']+base['comps']
    old_ids={c['id']for c in base['comps']}
    items={c['id']:c for c in all_comps}
    films=[v['code'] for v in plan['variants']]
    exposures={}
    for key in ['0']+films:
        space=Space(dict(comps=all_comps,assets=base['assets'],master='hooks_07' if key=='0'else 'film_'+key),draft=True)
        exposures[key]=space.exposures()
    records=[]; panels=[]
    for c in all_comps:
        cid=c['id'];ln=len(c['layers'])
        panels.append(dict(id=cid,name=c['name'],total=ln,old=cid in old_ids))
        for i in reversed(range(ln)):
            l=c['layers'][i];src=l.get('src','')
            frames={key:ranges(values[cid,i])for key,values in exposures.items()if values[cid,i]}
            records.append([cid,ln-i,l['name'],layer_kind(l,space),l.get('text',''),properties(l),l['f'],l['t']-1,frames,items[src]['name']if src in items else src])
    require(len(records)==receipt['native']['layers']and len(panels)==receipt['native']['comps'],'原生图层数或合成数不一致')
    cfg=dict(title=loc.get('title',j['title']),release=receipt['version'],aep=loc['aep'],layers=records,comps=panels,fps=j['fps'],n=j['frames'],k=doc['cut'],join=plan.get('join_frame',doc['cut']),archive=loc['archive'],reel=loc['reel'],variants=[])
    for k in ('reel','archive','aep'):
        require(contained(out.parent,cfg[k]).is_file(),'审片文件缺失 '+k)
    for v in plan['variants']:
        key=v['code'];row=loc['variants'][key]
        require(isinstance(row['at'],int) and 0<=row['at']<doc['cut'] and len(row['beats'])==len(v['shots']),'分镜时间或标题数错误')
        for fld in ['clean','pair']:require(contained(out.parent,row[fld]).is_file(),'找不到影片')
        poster=preview(row['at']/j['fps'],contained(out.parent,row['clean']))
        markers=[[s['f'],lab]for s,lab in zip(v['shots'],row['beats'])]
        markers.extend([[cfg['join'],'接回原版'],[doc['cut'],'共用正文']])
        ordered={f:n for f,n in markers}
        cfg['variants'].append(dict(code=key,label=row['label'],name=spec['outputs'][key]['name'],duration=doc['cut'],pair=row['pair'],clean=row['clean'],poster=poster,note=row['note'],edit=row['edit'],marks=list(ordered.items())))
    template=(HOME/'templates/variant-review.html').read_text(encoding='utf8')
    if len(films)==1:
        template=template.replace('<kbd>1</kbd><kbd>2</kbd><kbd>3</kbd>同帧换版','<kbd>1</kbd>定位当前版本')
    encoded=json.dumps(cfg,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('&',r'\u0026').replace('<',r'\u003c').replace('>',r'\u003e').replace('\u2028',r'\u2028').replace('\u2029',r'\u2029')
    write(out,template.replace('@@TITLE@@',html.escape(cfg['title'])).replace('@@DATA@@',encoded),new=True)
    return dict(comps=len(panels),layers=len(records),new=sum(not x['old']for x in panels),variants=films,sha256=sha(out))
if __name__=='__main__':
    p=argparse.ArgumentParser()
    for k in ('baseline','plan','spec','audit','locations','output'):p.add_argument('--'+k,type=Path,required=True)
    a=p.parse_args()
    print(pack(player(a.baseline,a.plan,a.spec,a.audit,a.locations,a.output)))
