"""One explicitly approved version. Fail closed on hand edits, unknown content, new files and links."""
from core import *
from ae_host import native, clone_ae, render, prepared, get_version
from analysis import frames
import zipfile, cv2 as cv
def registry(root):
    path=contained(root,'checks/owned.json')
    if not path.exists():return {'format':FORMAT,'id':read(root/'project.json')['id'],'units':{}}
    r=read(path)
    require(r.get('format')==FORMAT and r.get('id')==read(root/'project.json')['id'],'本项目的生成记录无效')
    return r
def sample_folder(root,kind,label,temporary):
    require(kind in ('asset','frames'),'未知抽帧类型')
    suffix=kind+'-'+name(label)
    path=contained(root,'checks/'+suffix+'-'+uuid.uuid4().hex[:10] if temporary else 'analysis/'+suffix)
    path.mkdir()
    if temporary:dump(path/'owner.json',dict(project=read(root/'project.json')['id'],dir=path.name),new=True)
    return path
def sample_guard(root,unit,files):
    require(unit.parent==root/'checks' and unit.is_dir() and re.fullmatch(
        r'(asset|frames)-[A-Za-z0-9][A-Za-z0-9_-]{0,39}-[0-9a-f]{10}',unit.name),'临时取样目录不符合登记规则')
    require(read(contained(unit,'owner.json'))=={'project':read(root/'project.json')['id'],'dir':unit.name},'临时取样归属异常')
    require(not any(p.is_dir() for p in unit.iterdir()),'临时取样含未知目录')
    if unit.name.startswith('asset-'):
        index=read(contained(unit,'index.json'))
        paths={Path(r['file'])for r in index}
        require(paths and all(f.parent==unit and re.fullmatch(r'[0-9]{3,}-[0-9]{5,}[.](png|jpeg|jpg)',f.name)for f in paths)
                and set(files)=={'owner.json','index.json'}|{f.name for f in paths},'选图小样清单异常')
    else:
        require(len(files)>1 and all(k=='owner.json' or re.fullmatch(r'F[0-9]{5,}[.]png',k)for k in files),'临时帧清单异常')
def sample_unused(root,unit):
    # If a trial image becomes a production reference, preserve the entire batch.
    for rel in ('specs','输入','production'):
        zone=contained(root,rel)
        if not zone.exists():continue
        for p in check_tree(zone):
            if p.suffix.casefold() in ('.json','.md','.py','.jsx','.txt','.yaml','.yml','.csv'):
                require(unit.name.casefold() not in p.read_text('utf-8-sig',errors='replace').casefold(),
                        '已成为制作依据，保留整组取样')
def review_unused(root,unit):
    from urllib.parse import unquote
    sample_unused(root,unit)
    listed=[p for p in root.iterdir()if p.suffix.lower()in ('.md','.html','.txt')and p.is_file()]
    guide=contained(root,'验收')
    if guide.is_dir():listed.extend(p for p in check_tree(guide)if p.suffix.lower()in ('.md','.html','.txt'))
    for doc in listed:
        require(not link(doc)and doc.resolve()==doc and doc.stat().st_size<=128*1024**2,'无法核对验收文档')
        data=unquote(doc.read_text('utf-8-sig',errors='replace')).replace('\\','/').casefold()
        require('checks/'+unit.name.casefold() not in data,'验收文档已引用复核目录，保留取证资料')

def review_guard(root,unit,files):
    """Only opt-in, version-specific read-only evidence. Never accept edits, source plans or videos."""
    require(unit.parent==contained(root,'checks')and unit.is_dir()and unit.resolve()==unit,'临时复核位置有变化')
    review=read(contained(unit,'review.json'))
    require(review.get('temporary')is True and review.get('reviewer')=='Codex'and not review.get('changes')and not review.get('plan')
            and review['project']==read(root/'project.json')['id']and review.get('folder')==unit.name,
            '复核区并非本次生成或含编辑成果')
    ver=name(review['version'])
    require(re.fullmatch(r'[a-f0-9]{64}',review['seal']),'旧版复核缺少封存凭据')
    manifest=review['manifest']
    required={'review.json','逐帧取证.html'}|set(manifest)
    require(set(files)==required or set(files)==required|{'decisions.json','复核结论.html'},'出现未登记的附加资料')
    require(not any(f.is_dir()for f in unit.iterdir()),'复核目录包含新增目录')
    for rel,h in manifest.items():
        require(re.fullmatch(r'(?:frame-\d{6,}|sheet-\d{4,})\.png',rel)and files[rel][1]==h,'复核项包含非取证画面或发生变化')
    return ver

def record_check(root,ver,stage,data):
    """Keep the accepted build evidence and explicitly register disposable diagnostics."""
    name(ver)
    require(stage in ('preflight','failed'),'不支持该验收记录类型')
    path=contained(root,'checks/'+ver+'-'+stage+'-'+uuid.uuid4().hex[:8]+'.json')
    dump(path,data,new=True)
    own(root,path,'report')
    return path
def report_id(path):
    m=re.fullmatch(r'([A-Za-z0-9][A-Za-z0-9_-]{0,39})-(preflight|failed)-[0-9a-f]{8}[.]json',path.name)
    require(m is not None,'未识别的检查报告')
    return m.group(1),m.group(2)
def own(root,unit,kind):
    root=absolute(root);unit=absolute(unit)
    base=unit.relative_to(root).as_posix();parts=safe_parts(base)
    require(len(parts)==2 and parts[0]in ('versions','checks','.work')and contained(root,base)==unit,'未知产物位置')
    if kind in ('temporary','report') and unit.is_file():files={'item':[unit.stat().st_size,sha(unit)]}
    else:files=inventory(unit)
    r=registry(root)
    if kind=='version':
        state=read(unit/'state.json')
        require(state.get('id')==r['id'] and state.get('version')==unit.name,'版本身份不一致')
        allowed={'AE工程.zip','build.json','state.json','inputs.json','source.json','checks.json','验收记录.md','seal.json','AE/打开工程.md','AE/Master.aep',
                 'Preview/成片.mp4','Preview/左右对照.mp4','Preview/逐帧审片.html','Preview/图层索引.html','Preview/修订对照.mp4'}
        allowed.update('AE/Media/'+v for v in read(unit/'inputs.json'))
        require(all(f in allowed or re.fullmatch('Preview/修改片段-[0-9]+[.]mp4',f)for f in files),'包含非插件文件，不登记自动清理')
    elif kind=='failed':
        require(parts[0]=='.work'and re.fullmatch(r'[A-Za-z0-9_-]+-[a-f0-9]{12}',unit.name),'不是自动生成的工作区')
        require(read(unit/'owner.json')=={'project':r['id'],'dir':unit.name} and (unit/'failed.json').is_file(),'无法证明失败工作区归属')
    elif kind=='sample':sample_guard(root,unit,files)
    elif kind=='review':
        review_guard(root,unit,files)
        previous=r['units'].get(base)
        if previous:
            require(previous['kind']=='review'and all(files.get(k)==v for k,v in previous['files'].items())
                    and set(files)-set(previous['files'])=={'decisions.json','复核结论.html'},'复核文件已经变动，禁止重登记')
    elif kind=='report':
        require(parts[0]=='checks' and unit.is_file()and unit.stat().st_nlink==1,'报告不属于当前项目或存在共享链接')
        report_id(unit)
    elif kind=='temporary':
        require(parts[0]=='checks'and unit.suffix=='.mp4','非授权临时文件')
    else:raise Problem('无法识别的文件类型')
    dirs=sorted(p.relative_to(unit).as_posix() for p in unit.rglob('*') if p.is_dir()) if unit.is_dir() else []
    require(all(not link(unit/d)for d in dirs),'不能登记目录链接')
    r['units'][base]={'kind':kind,'files':files,'folders':dirs}
    atomic(root/'checks/owned.json',r)
def locked_diagnostic(p):
    """Only a Windows sharing violation qualifies. Never open for writing or claim content validation."""
    if os.name!='nt':return False
    import ctypes as C
    from ctypes import wintypes as W
    kernel=C.WinDLL('kernel32',use_last_error=True)
    op=kernel.CreateFileW
    op.restype=W.HANDLE
    op.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,W.LPVOID,W.DWORD,W.DWORD,W.HANDLE]
    handle=op(str(p),0x80000000,7,None,3,0,None)
    if handle==C.c_void_p(-1).value:return C.get_last_error()==32
    kernel.CloseHandle(W.HANDLE(handle))
    return False

def extra_diagnostics(unit,entry):
    """Only recognize small, dated Adobe network diagnostics, never user notes or media.
    This is used only for a retained sealed version. Deletion always requires exact identity.
    """
    require(entry['kind']=='version','只可识别交付工程目录内的诊断文件')
    logs={}
    for p in checked_logs(unit):
        rel=p.relative_to(unit).as_posix()
        if rel in entry['files']:continue
        size=p.stat().st_size
        require(0<size<=256*1024 and p.stat().st_nlink==1,'诊断文件异常，请人工核查 '+rel)
        try:blob=p.read_bytes()
        except PermissionError:
            if not locked_diagnostic(p):raise
            # A dated sidecar in the RETAINED folder only. Do not inspect, copy or remove it.
            info=p.stat()
            require(info.st_size==size and info.st_nlink==1 and info.st_ino and not link(p),'只读附加文件变化')
            logs[rel]=[size,'locked',info.st_dev,info.st_ino,info.st_mtime_ns]
            continue
        require(b'\0'not in blob and re.search(rb'(?i)\bwinhttp[a-z_]*\b',blob) is not None,'未识别的附加文件 '+rel)
        logs[rel]=[size,hashlib.sha256(blob).hexdigest()]
    return logs

def checked_logs(unit):
    folder=contained(unit,'AE')
    for p in folder.iterdir():
        if re.fullmatch(r'gude-[0-9]{4}-[0-9]{2}-[0-9]{2}\.log',p.name):
            require(not link(p)and p.is_file()and p.resolve()==p,'无效的诊断记录路径')
            yield p

def unchanged(unit,entry,*,preserve_logs=None):
    require(not link(unit)and unit.exists(),'路径已改变')
    if entry['kind']in ('temporary','report'):
        require(unit.is_file()and unit.stat().st_nlink==1,'检查记录不是独立文件')
        files={'item':[unit.stat().st_size,sha(unit)]}
    else:
        files=inventory(unit,tuple(preserve_logs or ()))
        require(all(contained(unit,k).stat().st_nlink==1 for k in files),'存在共享硬链接')
        require(sorted(p.relative_to(unit).as_posix()for p in unit.rglob('*')if p.is_dir())==entry.get('folders'),'文件夹已改变或未登记')
    if preserve_logs:
        require(entry['kind']=='version' and preserve_logs==extra_diagnostics(unit,entry),'附加诊断文件有变化')
        require(set(preserve_logs).isdisjoint(entry['files']),'禁止排除受保护文件')
    require(files==entry['files'],'内容、路径或用户文件已改变')
def verified(root,j,ver):
    d=get_version(root,ver);reg=registry(root)
    rec=reg['units'].get('versions/'+ver)
    require(rec is not None and rec['kind']=='version','只有本项目生成且有记录的交付版可定稿')
    logs=extra_diagnostics(d,rec)
    unchanged(d,rec,preserve_logs=logs)
    s=read(d/'state.json');require(s['stage']=='delivered' and s['id']==j['id']and s['version']==ver,'非可定稿的版本')
    seal=read(d/'seal.json')
    require(seal['id']==j['id']and seal['version']==ver and seal['files']==inventory(d,('seal.json',*logs)) and fingerprint(seal['files'])==seal['key'],'验收包与已交付清单不符')
    qa=read(d/'checks.json')
    require(not qa['structural']['failures'] and not any(x['state']=='fail'for x in qa['picture']),'存在阻断性错误')
    require(not qa.get('measured',{}).get('failures'),'扩展验收存在未修复的错误')
    require(qa['package']['verified_in_independent_folder'] and qa['package']['sha256']==sha(d/'AE工程.zip')and qa['compare']['frames']==j['frames'],'缺少搬迁或逐帧验证证据')
    require(qa['package']['test']['checked_all_media_local'],'仍有外部引用')
    if logs:
        require(logs==extra_diagnostics(d,rec),'核对时诊断记录已变化')
        seal={**seal,'diagnostics':sorted(logs)}
        locked=sorted(k for k,row in logs.items() if len(row)>2)
        if locked:seal['locked_sidecars']=locked
    return seal
def package_receipt(folder,diagnostics=()):
    """Reconcile the delivery ZIP with every live AE dependency, without extracting or trusting filenames."""
    folder=absolute(folder)
    inputs=read(contained(folder,'inputs.json'))
    lookup={'AE/Media/'+k:h for k,h in inputs.items()}
    for extra in ('AE/Master.aep','AE/打开工程.md'):
        lookup[extra]=sha(contained(folder,extra))
    files={q.relative_to(folder).as_posix()for q in check_tree(contained(folder,'AE'))}
    excluded=set(diagnostics)
    require(excluded.isdisjoint(lookup)and all(re.fullmatch(r'AE/gude-[0-9]{4}-[0-9]{2}-[0-9]{2}\.log',k)for k in excluded)
            and files==set(lookup)|excluded,'工程目录与登记的依赖清单不符')
    files-=excluded
    archive=contained(folder,'AE工程.zip')
    try:
        with zipfile.ZipFile(archive)as z:
            names=z.namelist()
            require(len(names)==len(lookup)==len(set(n.casefold()for n in names))and set(names)==files,'交付包文件遗漏、重复或出现额外条目')
            for k,h in lookup.items():
                safe_parts(k);info=z.getinfo(k);target=contained(folder,k)
                require(not info.flag_bits&1 and info.external_attr>>28!=10 and info.file_size==target.stat().st_size and sha(target)==h,'依赖字节或类型不符 '+k)
                with z.open(info)as fd:require(hashlib.file_digest(fd,'sha256').hexdigest()==h,'交付包与工程文件不同 '+k)
    except (zipfile.BadZipFile,RuntimeError,EOFError)as ex:
        raise Problem('交付包无法完整读取 '+str(ex))from ex
    return dict(entries=len(lookup),dependencies=len(inputs),zip_sha256=sha(archive),payload=fingerprint(lookup),all_equal=True)

def approve(where,ver,confirmation):
    root,j=project(where)
    require(confirmation=='APPROVE-'+ver,'仅可按用户明确认可的版本定稿。定稿本身不执行清理。')
    seal=verified(root,j,ver)
    stamp=dict(id=j['id'],version=ver,key=seal['key'],aep=seal['files']['AE/Master.aep'][1],time=time.time())
    atomic(contained(root,'approval.json'),stamp)
    return {'approved':ver,'changed_files':['approval.json'],'cleared':False,'next':'盘点淘汰项及预计空间'}
def retention(where):
    root,j=project(where)
    approved=read(contained(root,'approval.json'));ver=name(approved['version']);seal=verified(root,j,ver)
    require(approved['id']==j['id'] and approved['key']==seal['key']and approved['aep']==seal['files']['AE/Master.aep'][1],'认可后工程有变化')
    current='versions/'+ver
    r=registry(root);items=[];skip=[];total=0
    protected=[Path(j['reference']).resolve()]
    for cat in (root/'analysis').glob('assets-*.json'):protected.append(Path(read(cat)['source']).resolve())
    for zone in ['versions','.work','checks']:
        for unit in sorted((root/zone).iterdir()):
            rel=unit.relative_to(root).as_posix()
            if rel==current:continue
            entry=r['units'].get(rel)
            if not entry:
                if zone!='checks' or unit.suffix=='.mp4':skip.append([rel,'不在生成清单中'])
                continue
            try:
                require(len(safe_parts(rel))==2 and contained(root,rel)==unit,'路径变化')
                require((zone,entry['kind'])in [('versions','version'),('.work','failed'),('checks','temporary'),('checks','report'),('checks','sample'),('checks','review')],'用途与目录不符')
                require(not any(p==unit or p.is_relative_to(unit) or unit.is_relative_to(p) for p in protected),'用户输入位于待处理范围内')
                unchanged(unit,entry)
                if zone=='versions':
                    badge=read(unit/'state.json')
                    require(badge['id']==j['id'] and badge['version']==unit.name and badge['stage']in ('built','delivered','failed'),'版本归属异常')
                elif zone=='.work':
                    require(read(unit/'owner.json')==dict(project=j['id'],dir=unit.name) and read(unit/'failed.json')['state']=='interrupted','临时记录不可信')
                elif zone=='checks' and entry['kind']=='sample':
                    sample_guard(root,unit,entry['files']);sample_unused(root,unit)
                elif zone=='checks' and entry['kind']=='review':
                    rv=review_guard(root,unit,entry['files'])
                    if rv==ver:continue
                    review_unused(root,unit)
                elif zone=='checks' and entry['kind']=='report':
                    rv,kind=report_id(unit)
                    if kind=='preflight'and rv==ver:continue
                elif zone=='checks':
                    require(unit.suffix=='.mp4' and re.fullmatch(r'[A-Za-z0-9_-]+-[0-9]+-[0-9]+-[0-9a-f]{8}[.]mp4',unit.name),'非段落试渲')
                size=sum(m[0] for m in entry['files'].values())
                items.append({'unit':rel,'files':len(entry['files']),'bytes':size,'key':fingerprint(entry)})
                total+=size
            except (OSError,ValueError,KeyError)as ex:skip.append([rel,str(ex)])
    plan={'id':j['id'],'keep':ver,'approval':approved,'targets':items,'skip':skip,'estimated_bytes':total,'permanent':True}
    if seal.get('diagnostics'):plan['kept_diagnostics']=seal['diagnostics']
    if seal.get('locked_sidecars'):plan['locked_sidecars']=seal['locked_sidecars']
    return {**plan,'receipt':fingerprint(plan)[:24]}

def safe_remove(root,unit,entry):
    """Only exact items in the owner inventory. No wildcards, shell, recursion-based deletion or symlinks."""
    require(unit.is_relative_to(root) and unit.resolve()==unit and unit!=root,'清理越界')
    unchanged(unit,entry)
    if entry['kind']=='sample':
        sample_guard(root,unit,entry['files']);sample_unused(root,unit)
    if entry['kind']=='review':
        require(review_guard(root,unit,entry['files'])!=read(contained(root,'approval.json'))['version'],'定稿取证必须保留')
        review_unused(root,unit)
    if entry['kind']in ('temporary','report'):
        unit.unlink();return
    folders={unit}
    for key,meta in entry['files'].items():
        p=contained(unit,key)
        require(p.is_file()and p.stat().st_nlink==1 and [p.stat().st_size,sha(p)]==meta,'文件被修改，已停止 '+key)
        a=p.parent
        while a!=unit:
            require(a.is_relative_to(unit),'目录超出范围')
            folders.add(a);a=a.parent
        p.unlink()
    # Only remove empty directories inside this owned subtree; never remove unknown files.
    for a in sorted(set(folders)|{contained(unit,path)for path in entry['folders']},key=lambda p:-len(p.parts)):
        require(a.is_relative_to(unit)and a.resolve()==a and not link(a),'目录改变')
        a.rmdir()

def clear(where,ver,receipt,confirmation,remaining=None):
    root,j=project(where)
    require(confirmation=='CLEAN-EXCEPT-'+ver,'必须已获清理授权，并精确指定唯一保留的版本')
    plan=retention(root)
    require(plan['receipt']==receipt and plan['keep']==ver,'清理清单、认可版本或文件变化，请重新盘点')
    lock=contained(root,'.clean.lock')
    write(lock,receipt,new=True)
    before=shutil.disk_usage(root).free
    try:
        _,_,d,doc=prepared(root,ver,False)
        before_pack=package_receipt(d,plan.get('kept_diagnostics',[]))
        # Reopen an independent clone, verifying all references, before touching any old version.
        with scratch(root,'before')as tmp:
            a=clone_ae(d,tmp)
            proof=native(root,a.parent,doc,j,True)
            require(proof['checked_all_media_local'],'媒体不独立')
        require(retention(root)['receipt']==receipt,'清理前文件发生变化')
        reg=registry(root);cleared=[];skip=list(plan['skip']);reclaimed=0
        for item in plan['targets']:
            key=item['unit']
            require(key!='versions/'+ver and len(safe_parts(key))==2 and key in reg['units'],'保留项被误选')
            entry=reg['units'][key]
            require(item['key']==fingerprint(entry),'处理清单变化')
            try:
                unit=contained(root,key)
                require(read(root/'approval.json')==plan['approval'],'用户认可版本已变化')
                require(sha(d/'AE/Master.aep')==plan['approval']['aep'],'定稿工程发生变化')
                require(verified(root,j,ver)['key']==plan['approval']['key'],'定稿素材或媒体发生变化')
                safe_remove(root,unit,entry)
            except (OSError,ValueError)as ex:
                skip.append([key,'跳过或未完全清理 '+str(ex)]);continue
            cleared.append(key);reclaimed+=item['bytes'];del reg['units'][key]
            atomic(root/'checks/owned.json',reg)
        verified(root,j,ver)
        with scratch(root,'after')as tmp:
            a=clone_ae(d,tmp)
            post=native(root,a.parent,doc,j,True)
            n=min(4,j['frames'])
            render(root,a,tmp/'proof.mp4',j,0,n)
            diff=[float(cv.absdiff(x,y).mean())for x,y in zip(frames(tmp/'proof.mp4'),frames(d/'Preview/成片.mp4'))]
            require(len(diff)==n and max(diff)<10,'清理后画面与已认可版本不一致')
        require(package_receipt(d,plan.get('kept_diagnostics',[]))==before_pack,'清理前后工程依赖或交付包不一致')
        answer=dict(kept=ver,removed=cleared,skipped=skip,complete=not skip,package_before_after=before_pack,removed_file_bytes=reclaimed,
           measured_free_space_change=shutil.disk_usage(root).free-before,post_reopen=post,rechecked_frames=n,max_difference=max(diff))
        dump(root/'checks'/('cleanup-'+str(time.time_ns())+'.json'),answer,new=True)
        return answer
    finally:
        if lock.is_file()and not link(lock)and lock.read_text(encoding='utf8')==receipt:lock.unlink()

