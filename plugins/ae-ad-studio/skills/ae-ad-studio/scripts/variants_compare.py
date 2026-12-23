"""Produce one synchronized side-by-side sequence and labeled full comparisons.
The label strip is extra canvas. The pictures are never scaled, re-timed or covered.
"""
from pathlib import Path
import json,os,re,math,sys,argparse
from core import ff,read,require,dump,sha,absolute,probe,video,rate,audio
from guarded_cut import manifest
from fractions import Fraction
def tx(text,x,y,px,color,font='msyhbd.ttc',enable='',expr=False):
    if not expr:
        require(isinstance(text,str) and re.fullmatch(r'[\w \-·｜、　（）／ ×]+',text) and len(text)<=44,'仅接受简短安全标题')
    v="drawtext=fontfile="+font+":text='"+text+"':fontsize="+str(px)+":fontcolor=0x"+color+':x='+str(x)+':y='+str(y)+':fix_bounds=1'
    if enable:v+=":enable='"+enable+"'"
    return v
def bar(x,y,w,h,color,enable=''):
    f=f'drawbox=x={x}:y={y}:w={w}:h={h}:color=0x{color}:t=fill'
    if enable:f+=":enable='"+enable+"'"
    return f
def style(ref,variants,plan,short):
    meta=probe(ref);m=video(meta)
    k=plan['change'][1];n=plan['frames'];speed=Fraction(plan['rate'])
    q=plan.get('join_frame',k)
    w,h=m['width'],m['height']
    require(w%2==h%2==0 and w>=480 and 1<=len(variants)<=9,'左右对照需要偶数画幅，单屏宽至少 480')
    u=w/750; cap=2*round(48*u);d=4;offset=w+d;hh=h+cap
    def dim(v):return round(v*u)
    lhs=['[0:v]'];rhs=[];a=[];v=[]
    if short:
        lhs=['[0:v]trim=end_frame='+str(k)+',setpts=PTS-STARTPTS,loop=loop='+str(len(variants)-1)+':size='+str(k)+':start=0,setpts=N/('+str(plan['rate'])+'*TB)[left]']
        for i in range(len(variants)):
            v.append(f'[{i+1}:v]trim=end_frame={k},setpts=PTS-STARTPTS[b{i}]')
        rhs=[''.join(f'[b{i}]'for i in range(len(variants)))+f'concat=n={len(variants)}:v=1:a=0[right]']
        if audio(meta):
            sr=int(audio(meta)['sample_rate'])
            samples=round(k/speed*sr)
            a=['[0:a]atrim=end_sample='+str(samples)+',asetpts=N/SR/TB,aloop=loop='+str(len(variants)-1)+':size='+str(samples)+',atrim=end_sample='+str(samples*len(variants))+',asetpts=N/SR/TB[a]']
        total=k*len(variants)
    else:
        require(len(variants)==1,'一次只输出一个长片对照')
        lhs=['[0:v]setpts=PTS-STARTPTS[left]'];rhs=['[1:v]setpts=PTS-STARTPTS[right]']
        total=n
    # 4 px gutter. No overlay or scaling inside the original picture.
    filters=lhs+v+rhs+a+[f'[left]pad={w+d}:{hh}:0:{cap}:0x121924[l]',f'[right]pad={w}:{hh}:0:{cap}:0x121924[r]']
    strip=['[l][r]hstack=inputs=2:shortest=1',bar(0,cap-4,w,4,'EFB95E'),bar(offset,cap-4,w,4,'52D9C5'),
        tx('REF',dim(28),dim(29),dim(40),'F3C271','consolab.ttf'),bar(dim(124),dim(26),2,dim(39),'515967'),
        tx('原版',dim(146),dim(28),dim(36),'EFF3F9')]
    lhsnote='开头 · 重放' if short else '原始时间线'
    strip.append(tx(lhsnote,w-dim(28)-dim(25)*len(lhsnote),dim(36),dim(24),'A6B2C2'))
    for i,(nm,path)in enumerate(variants):
        seq,title=nm.split('_',1)
        enable=f'between(n,{k*i},{k*i+k-1})' if short else ''
        strip.extend([tx(seq,offset+dim(35),dim(26),dim(43),'60E6CD','segoeuib.ttf',enable),bar(offset+dim(92),dim(26),2,dim(39),'515967',enable),tx(title,offset+dim(117),dim(28),dim(36),'F0F5F9','msyhbd.ttc',enable)])
        if short:strip.append(tx(f'0{i+1}  /  0{len(variants)}'.replace('/','／'),offset+w-dim(177),dim(35),dim(25),'8FE0D3','msyhbd.ttc',enable))
        else:
            strip.extend([tx('新开头',offset+w-dim(108),dim(35),dim(25),'8FE0D3','msyhbd.ttc',f'lt(n,{q})'),
                      tx('已接回原版',offset+w-dim(157),dim(35),dim(25),'94B6C3','msyhbd.ttc',f'gte(n,{q})')])
    strip.append('format=yuv420p[pair]')
    filters.append(','.join(strip))
    return ';'.join(filters),total,cap,d,bool(audio(meta))

def pair(ref,variants,plan,out,short=False):
    # Inputs must be independently verified clean masters.
    require(not out.exists()and not out.is_symlink(),'对照文件已存在')
    out.parent.mkdir(exist_ok=True,parents=True)
    fonts=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'
    for f in ('msyhbd.ttc','consolab.ttf','segoeuib.ttf'):require((fonts/f).exists(),'标题字体不可用 '+f)
    g,n,cap,gap,has_audio=style(ref,variants,plan,short)
    args=['-xerror','-filter_complex_threads',4,'-i',ref]
    for nm,item in variants:args.extend(['-i',item])
    args+=['-filter_complex',g,'-map','[pair]']
    if has_audio:
        args+=['-map','[a]','-c:a','aac','-b:a','256k']if short else['-map','0:a:0','-c:a','copy']
    else:args+=['-an']
    args+=['-r',plan['rate'],'-fps_mode','cfr','-c:v','libx264','-crf',16,'-preset','veryfast','-threads',6,'-pix_fmt','yuv420p','-movflags','+faststart',out]
    ff(*args,cwd=fonts,timeout=2700)
    meta=probe(out,count=True);vm=video(meta);s=video(probe(ref))
    require(int(vm['nb_read_frames'])==n and vm['width']==s['width']*2+gap and vm['height']==s['height']+cap and Fraction(vm['avg_frame_rate'])==Fraction(plan['rate']),'对照尺寸或时间错误')
    require(sum(r['codec_type']=='audio' for r in meta['streams'])==int(has_audio),'音轨数错误')
    if has_audio:
        require(abs(float(audio(meta)['duration'])-n/float(Fraction(plan['rate'])))<0.04,'对照原声时长错误')
        if not short:require(manifest(ref,'a')==manifest(out,'a'),'对照音轨变更')
    return dict(file=out.name,frames=n,width=vm['width'],height=vm['height'],header=cap,divider=gap,src=[x[0]for x in variants],sha256=sha(out))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    for k in ('reference','plan','spec','clean','output','report'):p.add_argument('--'+k,type=Path,required=True)
    args=p.parse_args();plan=read(args.plan);spec=read(args.spec)
    rows=[];out=absolute(args.output);clean=absolute(args.clean);ref=absolute(args.reference)
    clips=[(spec['outputs'][v['code']]['name'],clean/(spec['outputs'][v['code']]['name']+'.mp4'))for v in plan['variants']]
    require(all(Path(f).parent==clean and re.fullmatch(r'[A-Za-z0-9]{1,2}_[\w ·]{1,10}',name)for name,f in clips),'文件名不合法')
    if len(clips)>1:rows.append(pair(ref,clips,plan,out/'00_开头对照.mp4',True))
    for n,f in clips:rows.append(pair(ref,[(n,f)],plan,out/(n+'_左右对照.mp4')))
    dump(args.report,rows,new=True)
