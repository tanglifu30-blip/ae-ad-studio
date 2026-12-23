"""Optional spacing checks for ordered, co-visible 2D lanes in one battlefield."""
from armory import only
from core import require
from coordinates import property_at
from timeline import numeric

def formations(w,rows):
    require(isinstance(rows,list) and 0<len(rows)<=256,'并排队形应是非空镜头列表')
    out=[]
    for group in rows:
        fields='comp members start end min_x max_x max_y'
        only(group,fields,'队形')
        require(set(group)==set(fields.split()),'队形须指定合成、从左到右的成员、区间和间距')
        names=group['members'];cid=group['comp']
        require(isinstance(cid,str)and cid in w.cs and isinstance(names,list)and 2<=len(names)<=32 and
                all(isinstance(s,str) and s for s in names)and len(set(names))==len(names),'队形需要同一合成中不同的成员')
        lo=group['start'];hi=group['end'];a=group['min_x'];b=group['max_x'];h=group['max_y']
        require(type(lo)is int and type(hi)is int and 0<=lo<hi<=w.cs[cid]['n'],'队形帧区间越界')
        require(all(numeric(x) for x in [a,b,h])and 0<a<=b and h>=0,'队形间距无效')
        actors=[w.key(cid,k) for k in names]
        for k in actors:
            x=w.row(k)
            require('parent' not in x and x['f']<=lo and hi<=x['t'],'队形成员需要全程有效的同级位置层')
        for f in range(lo,hi):
            pts=[property_at(w.row(k),'p',f)for k in actors]
            for i,(l,r) in enumerate(zip(pts,pts[1:])):
                dx=r[0]-l[0];dy=abs(r[1]-l[1])
                require(a-.01<=dx<=b+.01 and dy<=h+.01,
                        f'队形间距 {cid} F{f} {names[i]} → {names[i+1]}，横向 {dx:.2f}，纵向 {dy:.2f}')
        out.append(dict(group,actors=actors))
    return out
