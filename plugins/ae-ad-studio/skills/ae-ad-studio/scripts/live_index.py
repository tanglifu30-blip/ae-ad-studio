"""Extend the delivery's offline index with the exact expression dependency graph."""
from core import require
from coordinates import ranges,index_in
from live import compile_live

def append_banks(doc,native,space,spans,db,rows,lookup):
    if not native.get('live'):return None
    plan=compile_live(doc)
    require(plan and all(native['live'].get(key)==n for key,n in plan['summary'].items()),'AE 联动回执和时间轴不匹配')
    for i,bank in enumerate(plan['banks']):
        cid=bank['id'];clips=bank['clips'];count=len(clips)
        require(cid not in db,'弹型库重名')
        use=[r for r in plan['items']if r.get('bank')==cid]
        folder=db[clips[0]['src']][1]
        db[cid]=['联动 ｜ 发射弹型 '+str(i+1),folder,count,sorted({r['cid']for r in use})]
        scheduled={row['src']:0 for row in clips}
        for item in use:
            c=item['cid'];index=item['i']
            old=space.cs[c]['layers'][index]['src']
            scheduled[old]|=spans[c,index]
            rows[lookup[c,item['n']-index]][4]=cid
        for number,slot in enumerate(reversed(clips),1):
            src=slot['src'];at=slot['at']
            lookup[cid,number]=len(rows)
            rows.append([cid,number,db[src][0],'预合成',src,at,at+slot['n']-1,
                         ranges(scheduled[src]),'','','','换弹素材，关联帧按交付时的档位计算'])
            if cid not in db[src][3]:db[src][3].append(cid)
    return plan

def connect(data,doc,plan,lookup,space):
    if not plan:return
    rows=data['rows'];db=data['db']
    def key(cid,i):return lookup[cid,db[cid][2]-i]
    graph={}
    def endpoints(k):
        return graph.setdefault(k,dict(roles=[],controls=[],reads=[],drives=[]))
    for rec in plan['items']:
        cid=rec['cid'];k=key(cid,rec['i']);row=rows[k]
        node=endpoints(k)
        node['roles']=rec['roles']
        node['controls']=[v['name'] for v in rec['controls']]
        if rec.get('trim'):
            row[5]=rec['trim'][0];row[6]=rec['trim'][1]-1
        row[11]=' · '.join(filter(None,[row[11],'表达式',*node['roles'],*node['controls']]))
        for other in rec['inputs']:
            ref=key(*other)
            if ref not in node['reads']:
                node['reads'].append(ref);endpoints(ref)['drives'].append(k)
    data['wiring']=graph;data['rig']=plan['summary']
    segments=doc['review']['live'].get('segments')
    if not segments:return
    by_burst={v['id']:v for v in doc['review']['combat']['volleys']}
    shots={v[1].rsplit(' · ',1)[-1]:v for v in data['shots']}
    events={(e[2],e[-1][2][0]):e for e in data['events']}
    originals={}
    for r in segments['contacts']:
        idx=space.cs[r['comp']]
        event=events.get((r['comp'],key(r['comp'],index_in(idx,r['shot']))))
        if event is None:continue
        burst=by_burst[r['volley']];shot=shots.get(r['volley'])
        require(shot is not None,'索引找不到分段齐射')
        def merge(dest,rels):
            for i,f,role in rels:
                if all(old[0]!=i for old in dest):dest.append([i,f,role])
        if r.get('inferred')and not shot[1].endswith(' · 推定'):shot[1]+=' · 推定'
        for flash in segments.get('flashes',[]):
            if flash['track']!=burst['track']:continue
            cid,i,l=space.ref(flash['path'])
            if l['f']<=burst['at']<l['t']:merge(shot[-1],[[key(cid,i),burst['at'],'枪焰']])
        # Keep sibling victims out of a single hit's detail. Show every hit on the launch group.
        launch_only=originals.setdefault(r['volley'],list(shot[-1]))
        merge(event[-1],launch_only);merge(shot[-1],event[-1])
    data['staged']=True
