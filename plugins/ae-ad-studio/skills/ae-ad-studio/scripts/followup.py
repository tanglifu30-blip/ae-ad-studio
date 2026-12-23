"""Local scene review for Codex. Sealed versions and source plans are inputs only."""
from core import *
from timeline import normalize
from ae_host import prepared,validate_sources,native,render
from lifecycle import verified
from rules import evaluate
from analysis import frames,reference
from delivery import compose_audio,combine,check_stream,compare
from audit import evidence
from vision import pixel_check
from itertools import zip_longest
import cv2 as cv
import numpy as np
import casebook,adjust

def extra_tests(doc,rules):
    if rules is None:return
    require(isinstance(rules,dict)and rules and set(rules)<={'probes','checks','sources','rescans','sprites','facing'},'只能追加测量、原序列、方向或来源')
    view=doc.setdefault('review',{})
    from actors import merge
    merge(view,rules)
    additions=rules.get('probes',[])
    require(isinstance(additions,list)and isinstance(rules.get('checks',[]),list),'附加规则必须是数组')
    view.setdefault('probes',[]).extend(additions)
    # Additional rescans may fill gaps and expose disagreements, but cannot weaken an existing measurement.
    extras=rules.get('rescans',{})
    require(isinstance(extras,dict),'补测按原测量名称绑定')
    for key,value in extras.items():
        targets=[q for q in view['probes']if q['name']==key and q.get('mode')=='component']
        require(len(targets)==1 and 'rescan'not in targets[0],'没有唯一补测目标，或已存在补测定义')
        require(isinstance(value,dict)and not value.get('min_fill'),'既有测量不允许降低初测权重。可另外增加独立测量。')
        targets[0]['rescan']={**value,'preserve':True}
    for check in rules.get('checks',[]):
        require(isinstance(check,dict)and check.get('type')in ('phases','joint'),'只可追加关节与状态约定')
        doc.setdefault('checks',[]).append(check)
    if 'sources'in rules:
        require('sources'not in view or view['sources']==rules['sources'],'原有来源不能更换')
        view['sources']=rules['sources']

def workspace(j,tmp):
    require(tmp.parent==absolute(tempfile.gettempdir()).resolve() and tmp.resolve()==tmp and not link(tmp),'试做地址异常')
    (tmp/'.work').mkdir();(tmp/'checks').mkdir()
    dump(tmp/'project.json',j,new=True)

def render_check(p,j,doc,media,work,step):
    kit=contained(work,step);kit.mkdir();ae=kit/'AE';ae.mkdir()
    _,files=validate_sources(p,j,doc,media)
    checks=evaluate(doc)
    require(not checks['failures'],'结构规则未通过 '+str(checks['failures'][:4]))
    for rel,digest in files.items():
        f=copynew(contained(media,rel),contained(ae,'Media/'+rel))
        require(sha(f)==digest,'试做素材有变化')
    result=native(work,ae,doc,j)
    raw=render(work,ae/'Master.aep',kit/'raw.mp4',j)
    pictures=pixel_check(work,j,doc,ae/'Master.aep',raw,kit)
    clip=kit/'AE.mp4';pair=kit/'side.mp4'
    how=compose_audio(j,p,raw,clip)
    check_stream(clip,j)
    combine(j,reference(p,j),clip,pair)
    compared=compare(j,reference(p,j),clip,pair,windows=doc.get('review',{}).get('alignment',[]))
    measured=evidence(p,j,doc,files,clip,pair)
    return clip,pair,dict(structure=checks,native=result,picture=pictures,compared=compared,measured=measured,audio=how)

def protected(j,before,after,log):
    changed=set(row['frame']for row in log)
    diffs=[];total=0
    for f,(a,b)in enumerate(zip_longest(frames(before),frames(after))):
        require(a is not None and b is not None and a.shape==b.shape,'试做片未按时间对齐')
        if f not in changed:
            diffs.append((float(cv.absdiff(a,b).mean()),f))
        total+=1
    require(total==j['frames'],'试做复测帧数不完整')
    worst,idx=max(diffs,default=(None,None));mean=float(np.mean([v for v,f in diffs]))if diffs else None
    return dict(frames=len(diffs),worst_frame=idx,max_channel_mae=worst,channel_mae=mean,
                stable=bool(diffs)and worst<=5 and mean<2.5)

def warnings(qa):
    queue={};other=[]
    q=qa['compared']
    for key,title in [('inspect_dark','异常暗场'),('inspect_bright','异常亮场'),('repeated_frames','重复帧')]:
        if q.get(key):queue[title]=q[key]
    from actors import turn_queue
    turn_queue(qa.get('structure',{}).get('actors',{}).get('facing',{}),queue,other)
    for item in qa['picture']:
        if item['rule']=='R14':
            if item.get('pixel_alerts'):queue['R14 · 遮挡或匹配冲突']=item['pixel_alerts']
            continue
        if item['state']=='pass':continue
        if item.get('frames'):queue.setdefault(item['rule'],[]).extend(item['frames'])
        else:other.append(item['rule']+' 无完整取样帧，请另查动作合同与遮挡')
    if qa['measured']['sound']['state']=='manual':other.append('原声有低置信窗口，需由 Codex 听审')
    return queue,other

def blockers(qa):
    return [*qa['structure']['failures'],*qa['measured']['failures'],
            *[q for q in qa['picture']if q['state']=='fail']]

def destination(root,out):
    dest=absolute(out)
    require(not dest.exists()and not link(dest)and dest.parent.is_dir()and dest.resolve()==dest,'复核结果必须使用已有目录下的新文件夹')
    safe_parts(dest.name)
    if dest.is_relative_to(root):
        require(dest.parent==contained(root,'checks'),'项目内只在 checks 的新子目录中留存复核记录')
    require(not dest.is_relative_to(HOME.parents[2]),'不能把复核文件写到插件包')
    return dest

def review(root,j,out,*,version=None,plan=None,rules=None,bindings=None,extra=(),media=None,keep_video=False,detail=(),temporary=False):
    require(bool(version)!=bool(plan),'请选择一个封存版或一份源时间轴')
    require(not version or not media,'封存版不能改用其他素材')
    require(not keep_video or bindings,'复核对照片需要提供本轮纠偏绑定')
    dest=destination(root,out)
    if temporary:
        require(version and not bindings and not keep_video and dest.parent==contained(root,'checks'),
                '仅本项目 checks 内的只读版本复核可登记为临时，保留所有试修成果')
    # Never create an evidence directory below a sealed project or other material library.
    for ancestor in dest.parents:
        if (ancestor/'project.json').is_file():
            require(ancestor==root and dest.parent==contained(root,'checks'),'不能在其他项目或封存文件中写取证结果')
    info=dict(plugin=VERSION,project=j['id'],reference_sha256=j['reference_sha256'],version=version,
              rate=j['rate'],width=j['width'],height=j['height'],frames=j['frames'])
    ref=reference(root,j)
    if version:
        _,_,d,doc=prepared(root,version)
        seal=verified(root,j,version);info['seal']=seal['key']
        source=d/'AE/Media'
    else:
        src=absolute(plan)
        info.update(plan=str(src),plan_sha256=sha(src))
        doc=normalize(root,j,read(src),'Review')
        source=absolute(media or contained(root,'media'))
    if rules:
        tests=read(rules);info['additional_rules']=fingerprint(tests)
        extra_tests(doc,tests)
    _,files=validate_sources(root,j,doc,source)
    if not version:info.update(input_files=files,media=str(source))
    info['inputs']=fingerprint(files)
    info['contract']=fingerprint(doc)
    requests=read(bindings)if bindings else None
    if bindings:info['bindings']=fingerprint(requests)
    with tempfile.TemporaryDirectory(prefix='ae-review-')as tmp:
        work=absolute(tmp)
        workspace(j,work)
        if version:
            before=contained(d,'Preview/成片.mp4');pair=contained(d,'Preview/左右对照.mp4')
            check_stream(before,j);check_stream(pair,j,2)
            comparison=compare(j,ref,before,pair,windows=doc['review'].get('alignment',[]))
            first=dict(structure=evaluate(doc),compared=comparison,picture=read(d/'checks.json')['picture'],
                    measured=evidence(root,j,doc,files,before,pair))
        else:
            before,pair,first=render_check(root,j,doc,source,work,'base')
        specs=doc.get('review',{}).get('probes',[])
        old=first['measured']['screen'];paths=[ref,before]
        info.update(before=first,output_sha256=sha(before),changes=[])
        next_rows=None;ok=False;new=None
        picture,unlocated=warnings(first)
        if version and not bindings:
            saved={x['rule'] for x in first['picture']}
            for test,check in zip(first['structure']['rules'],doc.get('checks',[]),strict=True):
                if test['rule']in saved:continue
                trace=check.get('visual',{}).get('frames',[])
                if trace:picture.setdefault(test['rule'],[]).extend(trace)
                elif all(key in check for key in ('start','end')):
                    picture.setdefault(test['rule'],[]).extend(range(check['start'],check['end']))
                if trace or not picture.get(test['rule']):
                    unlocated.append(test['rule']+' 没有封存的隐藏层实测证据，请用工作稿补测')
        if bindings:
            candidate,changes=adjust.propose(j,doc,old,requests)
            require(changes,'没有可安全应用的纠正，请检查缺测、绑定和容差')
            info['changes']=changes
            new,pair,second=render_check(root,j,candidate,source,work,'trial')
            next_rows=second['measured']['screen']
            gate=adjust.regression(old,next_rows,changes)
            guard=protected(j,before,new,changes)
            if not guard['stable']:gate['problems'].append({'reason':'无保护帧或非目标帧发生明显变化'})
            gate['problems'].extend(blockers(second))
            new_warnings,unlocated=warnings(second)
            for code,ids in new_warnings.items():
                added=sorted(set(ids)-set(picture.get(code,[])))
                if added:gate['problems'].append(dict(reason=code,frames=added))
                picture[code]=sorted(set(picture.get(code,[]))|set(ids))
            gate['accepted']=ok=not gate['problems']
            info.update(trial=gate,after=second,protected=guard,trial_sha256=sha(new),candidate_sha256=fingerprint(candidate))
            paths.append(new)
        info['blocking']=info['trial']['problems'] if bindings else blockers(first)
        info['unlocated']=unlocated
        jobs=casebook.tasks(j,specs,old,next_rows,info['changes'],extra,picture)
        info['cases']=jobs
        more=[(f,f+1)for f in set(detail)if not any(r['frame']==f for r in jobs)]
        if more:
            jobs=casebook.tasks(j,specs,old,next_rows,info['changes'],[*extra,*sorted(more)],picture)
            info['cases']=jobs
        dest.mkdir()
        manifest=casebook.boards(dest,j,paths,jobs,detail)
        if version:require(seal==verified(root,j,version),'复核期间原交付版发生变化')
        else:require(sha(src)==info['plan_sha256'],'源时间轴已变化')
        require(sha(j['reference'])==info['reference_sha256']and sha(before)==info['output_sha256'],'源视频已变化')
        require(validate_sources(root,j,doc,source)[1]==files,'原始素材发生变化')
        if ok:
            manifest['candidate.json']=sha(dump(dest/'candidate.json',candidate,new=True))
            if keep_video:
                for n,f in [('修正试片.mp4',new),('左右对照.mp4',pair)]:manifest[n]=sha(copynew(f,dest/n))
        info.update(manifest=manifest,reviewer='Codex',tool_scope='工作副本位置校正和逐帧复核，不改原件，不代替定稿')
        if temporary:info.update(temporary=True,folder=dest.name)
        dump(dest/'review.json',info,new=True)
        page=casebook.write_page(dest,info)
        if temporary:
            from lifecycle import own
            own(root,dest,'review')
    require(not work.exists(),'临时试渲目录未回收')
    return dict(report=str(dest/'review.json'),page=str(page),review=fingerprint(info),items=len(jobs),frames=len({j['frame']for j in jobs}),
                pages=[str(dest/k)for k in manifest if k.startswith('sheet-')],trial_accepted=ok if bindings else None,
                details=[str(dest/k)for k in manifest if k.startswith('frame-')],
                candidate=str(dest/'candidate.json')if ok else None,adjustments=len(info['changes']),blocking=info['blocking'],
                unlocated=info['unlocated'],reviewer='Codex',temporary_aep_removed=True,
                next_action='由 Codex 逐张查看所有图页及原尺寸证据并记录判读。存在缺陷时修改时间轴并重测，保持原交付版不变。' if jobs else
                    '没有已定位的疑点。由 Codex 检查未定位项和声明范围，按需添加测量或指定帧段，正常播放核对全片。')

