"""Serialise AE jobs per Windows session. An MP4 can exist and decode after a failed Adobe export."""
from core import Problem,require,ff
from contextlib import contextmanager
from pathlib import Path
import os,re,ctypes

# Unit tests can exercise a separate mutex without waiting for a feature-length render.
AE_MUTEX=r'Local\AE_Ad_Studio_native_render'

@contextmanager
def ae_slot():
    if os.name!='nt':
        yield
        return
    # The OS releases an abandoned mutex automatically, including when a CLI process crashes.
    from ctypes import wintypes as win
    dll=ctypes.WinDLL('kernel32',use_last_error=True)
    new=dll.CreateMutexW;new.argtypes=[win.LPVOID,win.BOOL,win.LPCWSTR];new.restype=win.HANDLE
    wait=dll.WaitForSingleObject;wait.argtypes=[win.HANDLE,win.DWORD];wait.restype=win.DWORD
    release=dll.ReleaseMutex;release.argtypes=[win.HANDLE];release.restype=win.BOOL
    close=dll.CloseHandle;close.argtypes=[win.HANDLE];close.restype=win.BOOL
    handle=new(None,False,AE_MUTEX)
    require(handle,'无法创建本机 AE 排队锁')
    entered=False
    try:
        while not entered:
            rc=wait(handle,1000)
            require(rc in (0,128,258),'AE 队列等待失败')
            entered=rc in (0,128)
        yield
    finally:
        if entered:release(handle)
        close(handle)

def decode_log(raw):
    if isinstance(raw,str):return raw
    for codec in ('utf-8-sig','gb18030','cp1252'):
        try:return raw.decode(codec)
        except UnicodeError:pass
    return raw.decode('utf-8','replace')

def evidence(log,expected=None):
    """Match the progress footer, never the number of progress lines. MFR can skip lines."""
    text=decode_log(log)
    errors=re.findall(r'^.*(?:耗尽了?内存|内存不足|无法分配内存|无法完成此导出|记录了\s*[1-9]\d*\s*个错误|表达式错误|渲染失败|'
                      r'out of memory|unable to allocate|ran out of memory|could not complete (?:this |the )?export|'
                      r'logged\s+[1-9]\d*\s+errors?|expression error|render failed|aerender\s+ERROR|(?:^|\s)ERROR\s*:).*$',
                      text,re.I|re.M)
    require(not errors,'AE 报错，输出隔离，禁止交付。'+str(errors[:2])[-640:])
    frames=[int(k)for k in re.findall(r'\d+[:;]\d+[:;]\d+[:;]\d+\s*\(\s*(\d+)\s*\)',text)]
    last=max(frames,default=None)
    return dict(last_progress=last,listed=len(frames),expected=expected,
                short=bool(expected and last is not None and last<expected))

def tail_check(path,n,report):
    # A time span renderer may report either local or absolute frame numbering. A deliberate
    # fade-to-black with complete progress is allowed. Never fabricate the remaining frames.
    require(type(n)is int and n>0,'渲染帧段无效')
    data=ff('-i',path,'-map','0:v:0','-an','-vf','scale=12:12:flags=area,format=gray',
            '-fps_mode','passthrough','-pix_fmt','gray','-f','rawvideo','pipe:1',binary=True)
    require(len(data)==n*144,'实际解码帧数与请求不一致')
    black=0
    for start in range(len(data)-144,-1,-144):
        if max(data[start:start+144])>2:break
        black+=1
    if report['short'] or report['last_progress'] is None:
        require(black<min(8,n),'AE 进度不完整且片尾连续黑屏，禁止使用补黑结果')
    return dict(report,black_tail=black,decoded_frames=n)

def inspect_output(args,log):
    if '-output'not in args or '-e'not in args or '-s'not in args:return None
    dest=Path(args[args.index('-output')+1])
    n=int(args[args.index('-e')+1])-int(args[args.index('-s')+1])+1
    report=evidence(log,n)
    if dest.is_file()and dest.stat().st_size>256 and dest.suffix.lower()=='.mp4':
        return tail_check(dest,n,report)
    return report
