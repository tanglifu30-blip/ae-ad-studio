"""Read-only remeasurement of a delivered version and common publication evidence."""
from core import *
from analysis import reference
import probes
from provenance import source_check
from sound import sound_check

def preflight(root,j,doc,files):
    review=doc.get('review',{})
    require(isinstance(review,dict),'review 应为对象')
    alignment=review.get('alignment',[])
    require(isinstance(alignment,list),'alignment 必须为数组')
    for x in alignment:
        require(probes.interval([x['start'],x['end']],j)and probes.rect(x['rect'],j) and probes.bounded(x['max_mae'],0,255),'对齐窗口无效')
    from rules import loc,find
    for r in doc.get('checks',[]):
        if r.get('type')not in ('joint','phases')or 'visual'not in r:continue
        view=r['visual']
        require(isinstance(view,dict) and set(view)<={'frames','hide','inside','outside','min_inside','max_outside'},
                '握点或状态的实渲检查字段错误')
        ids=view.get('frames');hide=view.get('hide')
        require(isinstance(ids,list) and ids and all(type(f)is int and 0<=f<j['frames']for f in ids)and
                len(set(ids))==len(ids),'实渲采样必须是唯一的主合成帧号')
        require(isinstance(hide,list) and hide,'请选择实渲对照要隐藏的图层')
        scene=loc(doc,r['comp'])
        require(len({id(find(scene,k))for k in hide})==len(hide),'实渲所选图层重复')
        inside=view.get('inside');outside=view.get('outside',[])
        require(isinstance(inside,list)and inside and isinstance(outside,list)and
                all(probes.rect(box,j,3)for box in inside+outside),'实渲检查框无效')
        require(probes.bounded(view.get('min_inside',6),.001,255) and probes.bounded(view.get('max_outside',5),0,255),
                '实渲差分门槛无效')
    from actors import source_receipt
    return {'screen':probes.validate(j,review.get('probes',[])),'origins':source_check(root,j,doc,files),
            'sequences':source_receipt(root,j,doc,files)}

def evidence(root,j,doc,files,single,pair):
    settings=doc.get('review',{})
    checks=preflight(root,j,doc,files)
    live=probes.measure(j,settings.get('probes',[]),reference(root,j),single)
    sound={'rule':'R12',**sound_check(j,single,pair)}
    results=[*live,checks['origins'],sound]
    return {'screen':live,'origins':checks['origins'],'sequences':checks['sequences'],'sound':sound,
            'not_declared':sorted((set(probes.CODES.values())-set(r['rule']for r in live)) |
                    {r['rule']for r in results if r['state']=='not_declared'}),
            'manual':[r.get('name',r['rule'])for r in results if r['state']=='manual'],
            'failures':[{'name':r.get('name',r['rule']),'reason':r.get('reason','声音采样或片内漂移超标')} for r in results if r['state']=='fail']}

def brief(measured):
    if measured is None:return {'state':'not_recorded','note':'本版交付时未保存扩展验收数据，可用 audit 只读复测'}
    return {**measured,'screen':probes.summarize(measured['screen'])}

def remeasure(where,ver,extra=None):
    """An optional rules file adds tests. It cannot replace or remove sealed checks or change the AEP."""
    from ae_host import prepared
    from lifecycle import verified
    from delivery import check_stream,compare
    from rules import evaluate
    from timeline import structural
    root,j,d,doc=prepared(where,ver)
    original=verified(root,j,ver)
    review=doc.setdefault('review',{})
    if extra is not None:
        rules=read(extra)
        require(isinstance(rules,dict)and rules and set(rules)<={'probes','checks','sources','sprites','facing'},'只能追加测量、原序列、方向或来源')
        from actors import merge
        merge(review,rules)
        new=rules.get('checks',[])
        require(isinstance(new,list) and all(isinstance(r,dict)and r.get('type')in ('joint','phases')and 'visual'not in r for r in new),'补测仅可增加不依赖重渲的关节或状态规则')
        doc.setdefault('checks',[]).extend(new)
        require(isinstance(rules.get('probes',[]),list),'附加 probes 应为数组')
        review.setdefault('probes',[]).extend(rules.get('probes',[]))
        if 'sources'in rules:
            require('sources'not in review or review['sources']==rules['sources'],'补测不得更换原版的来源限制')
            review['sources']=rules['sources']
    structural(doc,j)
    structure=evaluate(doc)
    files=read(d/'inputs.json')
    single=contained(d,'Preview/成片.mp4');pair=contained(d,'Preview/左右对照.mp4')
    check_stream(single,j);check_stream(pair,j,2)
    measured=evidence(root,j,doc,files,single,pair)
    compared=compare(j,reference(root,j),single,pair,windows=review.get('alignment',[]))
    require(original==verified(root,j,ver),'复测过程中交付文件有变化')
    preserved=read(d/'checks.json')['picture']
    saved=preserved
    if 'facing'in review and not any(r['rule']=='R14'for r in saved):
        from actors import direction_review
        saved=[*saved,direction_review(structure['actors']['facing'])]
    from casebook import guidance
    follow=guidance(measured['screen'],saved,compared,measured['sound'])
    pending=any(q['state']=='manual'for q in saved) or any(q['picture']=='manual' for q in structure['rules']if q['state']=='pass')
    saved_names={q['rule']for q in saved}
    for q in structure['rules']:
        if q['state']!='pass' or (q.get('picture')=='manual' and q['rule']not in saved_names):
            if q['rule']not in follow['objects']:follow['objects'].append(q['rule'])
    layout=read(d/'checks.json').get('text_layout',{})
    if layout.get('requires_review'):
        follow['text_warnings']=layout['warnings']
        pending=True
    if pending or structure['failures']:follow.update(required=True,action='recheck')
    return {'version':ver,'plugin':VERSION,'status':'fail'if structure['failures']or measured['failures']or any(q['state']=='fail'for q in saved)else (
              'manual'if measured['manual']or pending else 'pass'),
            'unchanged':True,'seal':original['key'],'reference_sha256':j['reference_sha256'],
            'extra_rules_sha256':fingerprint(rules)if extra is not None else None,
            'structure':structure,'measured':measured,'comparison':compared,
            'saved_picture_evidence':preserved,'additional_review':saved[len(preserved):],'manual_review_required':follow['required'] or pending,'codex_review':follow,
            'note':'实测源视频与交付视频。原生隐藏层差分沿用封存证据，本次没有改写工程或启动 AE。'}

