"""Verified H.264 stream join for an AE opening and its signed-off base.
Only closed, zero-B-frame AVC sources with a true keyframe at the join are accepted.
The complete AE render is independently compared before copying the approved tail.
"""
from core import (Problem, require, ff, run, sha, read, dump, absolute)
from fractions import Fraction
from pathlib import Path
import json,os,hashlib,re,tempfile,argparse,math

def signature(rows):
    return hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def manifest(p,st):
    out=run(['ffprobe','-v','error','-select_streams',st+':0','-show_entries',
       'stream=codec_name,extradata_hash,avg_frame_rate,width,height,pix_fmt,level,profile,time_base,has_b_frames,duration,start_pts,nb_frames,sample_rate,channels,color_space,color_transfer,color_primaries,color_range:packet=pts,dts,duration,flags,data_hash',
       '-show_data_hash','sha256','-of','json',p])
    r=json.loads(out)
    return (r['streams'][0],r['packets']) if r.get('streams') else ({},[])

def frame_signatures(p):
    rows=ff('-xerror','-i',p,'-map','0:v:0','-an','-fps_mode','passthrough','-pix_fmt','yuv420p','-f','framehash','-hash','sha256','-')
    return [x.split(',')[-1].strip()for x in rows.splitlines()if x and not x.startswith('#')]

def check_stream(m,pk,rate,n):
    require(m.get('codec_name')=='h264' and not m['has_b_frames']and m['pix_fmt']=='yuv420p','需要无 B 帧的 H.264 yuv420p 基准片')
    require(m.get('extradata_hash') and len(pk)==n and Fraction(m['avg_frame_rate'])==rate and m['start_pts']==0,'编码参数、帧率或帧数异常')
    step=1/Fraction(m['time_base'])/rate
    require(step.denominator==1 and all(p['pts']==p['dts']==i*step and p['duration']==step for i,p in enumerate(pk)),'非连续帧时间戳')
    require('K'in pk[0]['flags'],'首帧未独立编码')

def residual(raw,ref,start,n):
    g='[0:v]setpts=PTS-STARTPTS[r];[1:v]setpts=PTS-STARTPTS[b];[r][b]psnr=stats_file=-:shortest=1'
    stats=ff('-xerror','-i',raw,'-i',ref,'-filter_complex',g,'-an','-f','null','-')
    seq=[float(m) for m in re.findall(r'mse_avg:([\d.]+)',stats)]
    require(len(seq)==n,'AE 全片对照未覆盖所有帧')
    protected=seq[start:]
    worst=max(protected)
    require(worst<=32 and sum(protected)/len(protected)<=8,'AE 原生渲染的保护段信号异常，先检查工程和版本 '+str(worst))
    require(max(seq[:start])>30,'开头没有明显变化')
    return dict(total=n,checked=len(protected),range=[start,n],max_mse=worst,mean_mse=round(sum(protected)/len(protected),6),worst_frame=start+protected.index(worst))

def assemble_verified(ref,raw,plan,dest,report):
    ref,raw,dest,report=map(absolute,(ref,raw,dest,report))
    require(ref.is_file() and raw.is_file() and ref!=raw and dest.suffix.lower()=='.mp4' and report.suffix.lower()=='.json','输入或输出路径错误')
    require(not dest.exists() and not report.exists() and not dest.is_symlink() and not report.is_symlink(),'输出必须是新文件')
    n=plan['frames'];fps=Fraction(plan['rate']);stop=plan['change'][1];q=plan.get('join_frame',stop)
    require(type(q)is int and type(n)is int and type(stop)is int and 0<q<=stop<n and plan['change']==[0,stop] and plan['protect']==[stop,n] and plan['original_audio']is True,'保护段错误')
    sv,sp=manifest(ref,'v');rv,rp=manifest(raw,'v')
    check_stream(sv,sp,fps,n);check_stream(rv,rp,fps,n)
    require(sv==rv and 'K'in sp[q]['flags'],'编码不同或回接帧不可独立解码，停止无损拼接')
    sa,ap=manifest(ref,'a')
    require(not sa or sa['codec_name']=='aac','音轨需要单一 AAC 或静音')
    nat=residual(raw,ref,q,n)
    dest.parent.mkdir(parents=True,exist_ok=True);report.parent.mkdir(parents=True,exist_ok=True)
    clock=Fraction(sv['time_base']).denominator
    with tempfile.TemporaryDirectory(prefix='match-',dir=dest.parent)as td:
        td=Path(td)
        short,tail,txt,full=[td/x for x in ('first.mp4','approved.mp4','assembly.txt','ready.mp4')]
        parms=['-map','0:v:0','-an','-c:v','copy','-video_track_timescale',clock]
        ff('-i',raw,'-frames:v',q,*parms,short)
        ff('-ss',format(float(q/fps),'.9f'),'-i',ref,*parms,tail)
        txt.write_text("ffconcat version 1.0\nfile 'first.mp4'\nfile 'approved.mp4'\n",encoding='ascii')
        ff('-f','concat','-safe',1,'-auto_convert',0,'-i',txt,'-i',ref,'-map','0:v:0','-map','1:a:0?','-c','copy','-video_track_timescale',clock,'-movflags','+faststart',full)
        ov,op=manifest(full,'v');oa,outa=manifest(full,'a')
        check_stream(ov,op,fps,n)
        require(sv==ov and op==rp[:q]+sp[q:],'编码包或时间轴不匹配')
        require(oa==sa and outa==ap,'音频包或时间戳不同')
        f=frame_signatures(full);source=frame_signatures(ref);native=frame_signatures(raw)
        require(len(f)==len(source)==len(native)==n and f==native[:q]+source[q:],'逐帧解码未通过，检查关键帧与编码参数')
        changed=[i for i,(x,y) in enumerate(zip(f,source)) if x!=y]
        require(changed and max(changed)<q,'变更边界检查失败')
        m=dict(file=dest.name,frames=n,fps=str(plan['rate']),width=sv['width'],height=sv['height'],start=q,requested_start=stop,
          native_readback=nat,protected_equal=n-stop,earlier_equal=n-q,packets_equal=n-q,original_audio_packets=len(ap),
          changed=changed,packet_signature=signature(op[q:]),audio_signature=signature(outa),frame_signature=signature(f[q:]),
          original_hash=sha(ref),ae_render_hash=sha(raw),file_hash=sha(full),video_frames_sha256=f)
        # The temporary folder is a child of dest.parent. Publish only the fully verified output.
        require(not dest.exists() and not report.exists(),'输出已存在')
        os.link(full,dest)
        dump(report,m,new=True)
    return m

if __name__=='__main__':
    a=argparse.ArgumentParser()
    for k in ('reference','render','plan','output','report'):a.add_argument('--'+k,type=Path,required=True)
    v=a.parse_args()
    z=assemble_verified(v.reference,v.render,read(v.plan),v.output,v.report)
    print(json.dumps({k:z[k]for k in ('file','frames','start','earlier_equal','original_audio_packets')},ensure_ascii=False))
