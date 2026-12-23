"""Compare decoded audio to the source clock. A steady tone alone cannot prove sync."""
from core import *
import cv2 as cv
import numpy as np

HZ=8000

def pcm(path,seconds):
    # Ads are short. Limit the read to the relevant time including the search margin.
    raw=ff('-i',path,'-t',f'{seconds:.9f}','-map','0:a:0','-ac',1,'-ar',HZ,'-f','f32le','-',binary=True)
    return np.frombuffer(raw,dtype='<f4')

def alignment(a,b,*,max_ms=3,windows=5,minimum=.90):
    """Positive lag means the output is late. Trimmed leading/trailing silence is preserved."""
    n=min(len(a),len(b))
    require(n>0 and 0<max_ms<100 and 1<=windows<=15,'音频样本或容差无效')
    a,b=a[:n],b[:n]
    require(np.isfinite(a).all() and np.isfinite(b).all(),'音频解码数值无效')
    if n<HZ//8:return {'state':'manual','reason':'音轨过短，需听审','samples':[]}
    margin=min(HZ//4,n//10)
    length=min(2*HZ,max(1,(n-margin*2)//min(windows,3)))
    count=min(windows,max(1,(n-margin*2)//max(1,HZ//2)))
    starts=sorted(set(np.linspace(margin,n-length-margin,count,dtype=int).tolist()))
    checks=[]
    for t in starts:
        x=a[t:t+length]; y=b[t-margin:t+length+margin]
        point={'time_s':round(t/HZ,5)}
        checks.append(point)
        if x.std()<.00015:
            point.update(state='manual',reason='参考段过静')
            if b[t:t+length].std()>.01:point.update(state='fail',reason='静音段出现多余声音')
            continue
        if y.std()<.00005:
            point.update(state='fail',reason='有效声音消失')
            continue
        match=cv.matchTemplate(y[None,:],x[None,:],cv.TM_CCOEFF_NORMED)[0]
        best=int(np.argmax(match)); peak=float(match[best]); lag=(best-margin)*1000/HZ
        rival=match.copy()
        radius=max(round(HZ*max_ms/1000),2)
        rival[max(0,best-radius):best+radius+1]=-1
        gap=peak-float(rival.max())
        point.update(offset_ms=lag,peak=round(peak,6),zero_lag=round(float(match[margin]),6),separation=round(gap,5))
        if peak<minimum:point.update(state='fail',reason='未找到相符的原声片段')
        elif gap<.015:point.update(state='manual',reason='周期或重复声音产生多解')
        elif abs(lag)>max_ms:point.update(state='fail',reason='原声时间偏移')
        else:point['state']='pass'
    clear=[p['offset_ms'] for p in checks if 'offset_ms'in p and p['state']!='manual']
    drift=max(clear)-min(clear) if clear else None
    state='fail' if any(p['state']=='fail'for p in checks)or (drift is not None and drift>max_ms) else (
          'manual' if len(clear)<len(checks) else 'pass')
    return {'state':state,'samples':checks,'max_abs_ms':max(map(abs,clear),default=None),'drift_ms':drift,'tolerance_ms':max_ms,
            'zero_lag_correlation':round(float(np.corrcoef(a,b)[0,1]),7) if a.std()>.00005 and b.std()>.00005 else None}

def sound_check(j,single,pair):
    from delivery import stream
    if not j['source_audio']:
        require(all(not audio(probe(f))for f in (single,pair)),'静音参考出现新增音轨')
        return dict(state='not_applicable',mode='silent',samples=[])
    identical=stream(single,'0:a:0')==stream(pair,'0:a:0')
    require(identical,'独立成片与对照音频包不一致')
    shift=round(j.get('audio_offset',0)*HZ)
    n=round(Fraction(j['frames']*HZ,1)/Fraction(j['rate']))
    ref=pcm(j['reference'],(n+abs(shift))/HZ+.25)
    expected=np.zeros(n,np.float32)
    i=max(0,-shift); k=max(0,shift); copied=max(0,min(len(ref)-i,n-k))
    if copied:expected[k:k+copied]=ref[i:i+copied]
    out=pcm(pair,n/HZ+.25)
    require(len(out)+round(HZ*.05)>=n,'对照音频尾部缺失')
    info=alignment(expected,out)
    return dict(info,source_offset_samples=shift,rate_hz=HZ,packet_identity=identical)

def excerpt_check(j,right,short,a,b):
    """Cut the comparison reference at its native sample rate before downmixing.
    At fractional frame rates cutting at 8 kHz first can move a sample by half a period.
    """
    if not j['source_audio']:return {'state':'not_applicable','samples':[]}
    rate=Fraction(j['rate'])
    hz=int(audio(probe(right))['sample_rate'])
    u,v=[round(f*hz/rate)for f in (a,b)]
    # Read through the input from sample zero. Do not seek to a rounded video timestamp.
    raw=ff('-i',right,'-map','0:a:0','-af',f'atrim=start_sample={u}:end_sample={v},asetpts=PTS-STARTPTS',
           '-ac',1,'-ar',HZ,'-f','f32le','-',binary=True)
    left=np.frombuffer(raw,dtype='<f4')
    out=pcm(short,float(Fraction(b-a,1)/rate)+.2)
    require(len(left) and len(out),'返修片段原声缺失')
    return dict(alignment(left,out),start_sample=u,end_sample=v,source_rate=hz)

