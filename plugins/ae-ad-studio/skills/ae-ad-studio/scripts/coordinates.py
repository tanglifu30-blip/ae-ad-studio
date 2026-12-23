"""2D master-frame coordinates. Keep placements distinct even when they share one source."""
from core import require,Problem
from timeline import attachment,vec,keyed,sample
from collections import defaultdict
from graphlib import TopologicalSorter

def index_in(c,key):
    if type(key)is int:
        require(0<=key<len(c['layers']),'图层序号越界')
        return key
    require(isinstance(key,str) and key,'需要图层标识')
    for field in ('id','name'):
        hits=[i for i,l in enumerate(c['layers'])if l.get(field)==key]
        if hits:
            require(len(hits)==1,'图层不唯一 '+str(key))
            return hits[0]
    raise Problem('找不到图层 '+str(key)+' @ '+c['id'])

def mode(l,prop):
    curve=l.get('curve','linear')
    return curve if isinstance(curve,str)else curve.get(prop,'linear')

def property_at(l,k,f):
    if mode(l,k)=='smooth' and keyed(l[k]):
        require(f<=l[k][0][0] or f>=l[k][-1][0] or any(q[0]==f for q in l[k]),
                '含缓动的联动轨迹需逐帧实测或改用逐帧定位层')
    return sample(l[k],f,mode(l,k)=='hold')

def local_time(l,f):
    return sample(l['remap'],f) if l.get('remap')else f-l['start']

def present(l,f):
    return (l.get('visible',True) and l['f']<=f<l['t'] and property_at(l,'o',f)>0
            and all(abs(x)>.0001 for x in property_at(l,'s',f)))

def route(key,empty=False):
    if type(key)in(int,str):key=[key]
    require(isinstance(key,(tuple,list)) and (key or empty) and all(type(q)is int or
            (isinstance(q,str) and q)for q in key),'图层路径应是主合成起算的图层标识数组')
    return tuple(key)

def ranges(bits):
    """Inclusive contiguous runs encoded [start, last, start, last, ...]."""
    spans=[]
    while bits:
        first=(bits&-bits).bit_length()-1
        shifted=bits>>first
        stop=first+((shifted+1)&~shifted).bit_length()-1
        spans.extend((first,stop-1))
        bits&=~((1<<stop)-1)
    return spans

class Space:
    def __init__(self,doc,*,draft=False):
        self.doc=doc
        self.cs={c['id']:c for c in doc['comps']}
        self.main=doc['master']
        self.n=self.cs[self.main]['n']
        self.assets={x['id']:x for x in doc.get('assets',[])}
        self._routes={}
        self._times=None
        self._spans=None
        self.parents={key:set() for key in self.cs}
        self.incoming=defaultdict(list)
        for cid,c in self.cs.items():
            for i,l in enumerate(c['layers']):
                target=l.get('src')
                if target in self.cs:
                    self.parents[target].add(cid)
                    self.incoming[target].append((cid,i))
        self.order=list(TopologicalSorter({k:sorted(v) for k,v in self.parents.items()}).static_order())
        require(draft or (self.order and self.order[0]==self.main and all(self.parents[c] for c in self.order[1:])),'需要从主合成抵达所有子合成')

    def chain(self,path):
        key=route(path)
        if key not in self._routes:
            seq=[];cid=self.main
            for step in key:
                require(cid in self.cs,'路径中间层不是预合成 '+str(key))
                c=self.cs[cid];i=index_in(c,step);l=c['layers'][i]
                seq.append((cid,i,l))
                cid=l.get('src')
            self._routes[key]=seq
        return self._routes[key]

    def ref(self,path):
        return self.chain(path)[-1]

    def identity(self,path):
        return tuple(row[1]for row in self.chain(path))

    def prefix(self,cid,explicit=None):
        if explicit is not None:
            path=route(explicit,True)
            found=self.ref(path)[2].get('src') if path else self.main
            require(cid==found,'图层路径没有指向 '+cid)
            return path
        path=[]
        while cid!=self.main:
            up=self.incoming[cid]
            require(len(up)==1,'同一合成有多个实例，需指定 placement '+cid)
            cid,i=up[0]
            path.insert(0,i)
        return tuple(path)

    def at(self,path,f,allow_last=False):
        rows=self.chain(path);out=[];ok=0<=f<self.n
        for i,(cid,idx,l) in enumerate(rows):
            out.append((self.cs[cid],l,f))
            if not (allow_last and i==len(rows)-1):
                ok=ok and present(l,f)
            f=local_time(l,f)
        return ok,out

    def live(self,path,f):
        return self.at(path,f)[0]

    def time(self,path,f):
        ok,rows=self.at(path,f,True)
        require(ok,'所在预合成在主片第 '+str(f)+' 帧未启用')
        return rows[-1][2]

    def position(self,path,f,offset=(0,0),*,allow_last=False,stop=0,position_override=None):
        """Relative offset from the terminal anchor. Optionally stop in an ancestor's local space."""
        require(vec(offset,2),'锚点偏移应为二维坐标')
        ok,rows=self.at(path,f,allow_last)
        require(ok and 0<=stop<len(rows),'图层未启用或路径错误 '+str(path)+' F'+str(f))
        result=list(offset)
        for i in range(len(rows)-1,stop-1,-1):
            c,l,t=rows[i]
            if i!=len(rows)-1:
                child=self.cs[l['src']]
                a=l.get('a',[child['w']/2,child['h']/2])
                result=[x-y for x,y in zip(result,a)]
            if position_override is not None and i==len(rows)-1:
                l={**l,'p':position_override}
            result=attachment(l,t,result,c)
            ancestor=l
            while 'parent'in ancestor:
                ancestor=c['layers'][ancestor['parent']]
                require(all(abs(x)>.0001 for x in property_at(ancestor,'s',t)),'联动父层被缩到零')
        return result

    def sole(self,cid,idx,f):
        """A disabled source layer affects every enabled instance. Require just one at this instant."""
        def instants(node):
            if node==self.main:
                yield f
                return
            for up,slot in self.incoming[node]:
                layer=self.cs[up]['layers'][slot]
                for t in instants(up):
                    if present(layer,t):
                        at=local_time(layer,t)
                        if 0<=at<self.cs[node]['n']:yield at
        layer=self.cs[cid]['layers'][idx]
        live=(at for at in instants(cid) if present(layer,at))
        return next(live,None)is not None and next(live,None)is None

    def exposures(self):
        # In/out coverage is conservative. Visibility, alpha, occlusion and content are separate tests.
        if self._spans is not None:return self._spans
        times={cid:defaultdict(int) for cid in self.cs}
        for f in range(self.n):times[self.main][f]=1<<f
        spans={}
        for cid in self.order:
            instants=sorted(times[cid].items())
            for i,l in enumerate(self.cs[cid]['layers']):
                bits=0;child=l.get('src')
                for frame,b in instants:
                    if frame<l['f']:continue
                    if frame>=l['t']:break
                    bits|=b
                    if child in self.cs:
                        t=local_time(l,frame)
                        # Round only at the frame boundary. Keep subframes through nested time remaps.
                        t=round(t) if abs(round(t)-t)<1e-7 else round(t,8)
                        if 0<=t<self.cs[child]['n']:times[child][t]|=b
                spans[cid,i]=bits
        self._times=times;self._spans=spans
        return spans

    def mapped(self,cid,local):
        self.exposures()
        return self._times[cid].get(local,0)
