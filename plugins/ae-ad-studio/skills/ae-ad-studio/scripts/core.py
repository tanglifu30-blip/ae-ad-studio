"""Local project format, integrity and Windows-safe path helpers. No network clients."""
from __future__ import annotations
from pathlib import Path
from fractions import Fraction
import hashlib, json, math, os, re, shutil, subprocess, tempfile, time, uuid
from contextlib import contextmanager

HOME=Path(__file__).resolve().parent
FORMAT='ae-ad-studio/1'
VERSION=json.loads((HOME.parents[2]/'plugin.json').read_text(encoding='utf-8'))['version']
class Problem(ValueError): pass
def require(ok,msg):
    if not ok: raise Problem(str(msg))

def read(p):
    p=Path(p)
    require(p.is_file(),f'缺文件 {p}')
    return json.loads(p.read_text(encoding='utf-8-sig'),parse_constant=lambda v:require(False,'非法数值 '+v))

def pack(x):
    return json.dumps(x,ensure_ascii=False,allow_nan=False,indent=2)+'\n'
def dump(p,x,*,new=False):
    return write(p,pack(x),new=new)
def write(p,s,*,new=False):
    p=Path(p)
    p.parent.mkdir(parents=True,exist_ok=True)
    require(not link(p),'拒绝写入链接 '+str(p))
    with p.open('x' if new else 'w',encoding='utf-8',newline='\n') as f:f.write(s)
    return p
def atomic(p,x):
    p=Path(p)
    require(not link(p),'拒绝重定向')
    t=p.with_name('.'+p.name+'.'+uuid.uuid4().hex+'.tmp')
    dump(t,x,new=True)
    t.replace(p)
def sha(p):
    with Path(p).open('rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()
def fingerprint(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,allow_nan=False,ensure_ascii=True,separators=(',',':')).encode()).hexdigest()
def link(p):
    return p.is_symlink() or (hasattr(p,'is_junction') and p.is_junction()) or bool(p.exists() and getattr(p.lstat(),'st_file_attributes',0)&1024)
def absolute(path):
    p=Path(os.path.abspath(os.path.expanduser(str(path))))
    if os.name=='nt'and '~'in str(p):
        # TEMP commonly uses an 8.3 alias. Expand it without following junctions or symlinks.
        from ctypes import windll,create_unicode_buffer
        suffix=[];prefix=p
        while not prefix.exists()and prefix.parent!=prefix:
            suffix.append(prefix.name);prefix=prefix.parent
        buf=create_unicode_buffer(32768)
        n=windll.kernel32.GetLongPathNameW(str(prefix),buf,len(buf))
        if 0<n<len(buf):p=Path(buf.value).joinpath(*reversed(suffix))
    return p
def safe_parts(value):
    require(isinstance(value,str)and value and not value.startswith(('/','\\')) and '\\' not in value and not re.search(r'[<>:"|?*\x00-\x1f]',value),'路径无效 '+str(value))
    parts=value.split('/')
    for x in parts:
        require(x not in ('','.','..') and not x.endswith(('.', ' ')) and not re.match(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)',x,re.I),'危险的相对路径 '+value)
    return parts
def contained(root,rel):
    root=absolute(root)
    require(not link(root),'目录不能是链接 '+str(root))
    x=root
    for part in safe_parts(rel):
        x=x/part
        require(not link(x),'拒绝路径重定向 '+str(x))
    require(x.resolve().is_relative_to(root.resolve()),'路径超出根目录')
    return x
def check_tree(root):
    root=absolute(root)
    require(root.is_dir() and not link(root),'无效目录 '+str(root))
    for p in root.rglob('*'):
        require(not link(p) and (p.is_file() or p.is_dir()),'遇到链接或特殊文件 '+str(p))
        if p.is_file():yield p
def inventory(root,exclude=()):
    root=absolute(root)
    return {p.relative_to(root).as_posix():[p.stat().st_size,sha(p)] for p in sorted(check_tree(root)) if p.relative_to(root).as_posix() not in exclude}
def copynew(src,dst):
    require(src.is_file() and not link(src),'非普通文件 '+str(src))
    dst.parent.mkdir(parents=True,exist_ok=True)
    if dst.exists():
        require(dst.is_file()and not link(dst) and sha(src)==sha(dst),'目标已存在且内容不同，请换名 '+str(dst))
    else:
        with src.open('rb')as a,dst.open('xb') as b:shutil.copyfileobj(a,b,1024*1024)
        require(sha(dst)==sha(src),'复制检查失败 '+str(src))
    return dst
def name(value):
    require(isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,39}',value),'版本或编号须用字母、数字、_、-，最长 40 字符')
    safe_parts(value)
    return value
def project(where,reference=False):
    root=absolute(where)
    require(root.is_dir()and root.parent!=root and root.resolve()==root and not link(root),'项目目录必须是本机真实路径')
    j=read(contained(root,'project.json'))
    require(j.get('format')==FORMAT and re.fullmatch('[a-f0-9]{32}',str(j.get('id',''))),'项目格式不匹配')
    for k in ('analysis','media','specs','versions','checks','.work'):
        contained(root,k)
    if reference:
        p=Path(j['reference'])
        require(p.is_file()and sha(p)==j['reference_sha256'],'参考片丢失或变化，请重新分析并确认')
    return root,j
def run(args,*,cwd=None,timeout=900,binary=False):
    a=[str(s)for s in args]
    proc=subprocess.run(a,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,cwd=cwd,
                        timeout=timeout,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if proc.returncode:
        msg=(proc.stderr or proc.stdout)[-1400:].decode('utf-8','replace')
        raise Problem(f'{Path(a[0]).name} 执行失败 {proc.returncode} {msg}')
    return proc.stdout if binary else proc.stdout.decode('utf-8','replace')
def ff(*args,**kw):return run(['ffmpeg','-nostdin','-hide_banner','-v','error','-n',*args],**kw)
def probe(path,*,count=False):
    return json.loads(run(['ffprobe','-v','error','-print_format','json','-show_streams','-show_format',*(['-count_frames']if count else []),path]))
def video(meta):
    a=next((s for s in meta['streams']if s['codec_type']=='video'and not s.get('disposition',{}).get('attached_pic')),None)
    require(a,'缺少可读的视频轨')
    return a
def audio(meta):return next((s for s in meta['streams']if s['codec_type']=='audio'),None)
def rate(text):
    q=Fraction(str(text))
    require(1<=q<=99,'AE 项目帧率超出本插件的范围')
    return float(q)
def find_ae():
    env=os.getenv('AE_STUDIO_HOST')
    base=Path(os.getenv('ProgramFiles',r'C:\Program Files'))/'Adobe'
    candidates=[Path(env)]if env else sorted(base.glob('Adobe After Effects */Support Files'),reverse=True)
    for d in candidates:
        if all((d/x).is_file()for x in ['AfterFX.com','aerender.exe']):return d.resolve()
    return None
def doctor():
    import importlib.util,sys
    d=find_ae()
    mods={k:importlib.util.find_spec(k)is not None for k in ('cv2','numpy','PIL')}
    return {'plugin':VERSION,'python':sys.version.split()[0],'python_ok':sys.version_info>=(3,11),'modules':mods,
            'ffmpeg':shutil.which('ffmpeg'),'ffprobe':shutil.which('ffprobe'),'ae':str(d)if d else None,
            'ready':bool(d and all(mods.values())and shutil.which('ffmpeg')and shutil.which('ffprobe')and sys.version_info>=(3,11)),
            'image_provider':'Codex 内置生图，由对话技能调用','network_required_by_scripts':False}
SCRATCH_WARNINGS=[]
RENDER_RETRIES=[]
@contextmanager
def scratch(root,code):
    """Create only a unique, plugin-owned work area. Preserve failed runs for diagnosis."""
    root=absolute(root)
    name(code)
    p=contained(root,'.work/'+code+'-'+uuid.uuid4().hex[:12]);p.mkdir(parents=True)
    marker={'project':read(root/'project.json')['id'],'dir':p.name}
    dump(p/'owner.json',marker,new=True)
    try:
        yield p
    except BaseException:
        try:dump(p/'failed.json',{'time':time.time(),'state':'interrupted'},new=True)
        except OSError:pass
        try:
            from lifecycle import own
            own(root,p,'failed')
        except Exception:pass
        raise
    else:
        require(p.parent==root/'.work'and p.resolve()==p and read(p/'owner.json')==marker,'临时区身份变化')
        files=list(check_tree(p))
        dirs={q for q in p.rglob('*')if q.is_dir()}
        owner=p/'owner.json'
        def remove_one(q,directory=False):
            for i in range(6):
                require(q.resolve().is_relative_to(p) and not link(q),'临时文件越界')
                try:
                    if directory:q.rmdir()
                    else:q.unlink()
                    return
                except PermissionError:
                    if i>=5:raise
                    time.sleep(.5)
        try:
            for f in files:
                if f!=owner:remove_one(f)
            for d in sorted(dirs,key=lambda x:-len(x.parts)):remove_one(d,True)
            remove_one(owner)
            remove_one(p,True)
        except PermissionError:
            # A preview may still be held by the encoder. Never undo a successful publish for this.
            require(not link(p)and p.resolve()==p and p.is_dir()and set(check_tree(p))<=set(files)
                    and {q for q in p.rglob('*')if q.is_dir()}<=dirs,'临时区出现未知内容，停止自动登记')
            if not owner.exists():dump(owner,marker,new=True)
            require(read(owner)==marker,'临时区身份变化')
            dump(p/'failed.json',{'time':time.time(),'state':'interrupted','phase':'disposal'},new=True)
            from lifecycle import own
            own(root,p,'failed')
            SCRATCH_WARNINGS.append(dict(unit=p.relative_to(root).as_posix(),reason='文件仍被占用，已登记到下次清理清单'))
