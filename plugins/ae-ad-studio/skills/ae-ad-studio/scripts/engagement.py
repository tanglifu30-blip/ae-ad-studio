"""Opt-in combat evidence for a sealed delivery. All additional rules are additive and tied to that seal."""
from core import read,require,scratch,sha,fingerprint,contained
from ae_host import prepared,clone_ae
from lifecycle import verified,package_receipt
from rules import evaluate
from timeline import structural
from audit import preflight
from coordinates import Space
from armory import only

def load_case(where,ver,rules=None):
    root,j,d,doc=prepared(where,ver,False)
    seal=verified(root,j,ver)
    history=package_receipt(d,seal.get('diagnostics',[]))
    if rules is not None:
        addition=read(rules)
        only(addition,'seal checks combat','复测')
        require(addition['seal']==seal['key'],'补测规则不属于这一交付版本')
        if 'combat'in addition:
            review=doc.setdefault('review',{})
            require('combat'not in review or review['combat']==addition['combat'],'不能用补测规则替换原联动设计')
            review['combat']=addition['combat']
        tests=doc.setdefault('checks',[])
        prior={fingerprint(r)for r in tests}
        for r in addition.get('checks',[]):
            require(r.get('type')in ('hit','phases','joint'),'补测只可追加命中、状态、握点')
            if fingerprint(r)not in prior:
                tests.append(r);prior.add(fingerprint(r))
        structural(doc,j)
        preflight(root,j,doc,read(d/'inputs.json'))
    return root,j,d,doc,seal,history

def inspect_version(where,ver,rules=None,pixels=False):
    root,j,d,doc,seal,history=load_case(where,ver,rules)
    qa=evaluate(doc)
    metadata=qa['combat']
    counts={key:sum(r['type']==key for r in doc['checks'])for key in ('hit','joint','phases')}
    require(counts['hit'] or metadata['state']!='not_declared','没有可检查的联动或命中。请显式声明规则')
    result=dict(version=ver,seal=seal['key'],package=history,rules_sha256=sha(rules)if rules else None,
                structure=metadata,counts=counts,failures=list(qa['failures']),pixels='not_run')
    if not qa['failures']and pixels:
        from combat import examine
        from isolate import checks_to_tasks,run,summarize
        scene=Space(doc)
        tasks=checks_to_tasks(doc,enumerate(doc['checks']),scene)
        _,signals=examine(doc,scene)
        require(tasks or signals,'没有可用的画面证据')
        with scratch(root,'combat')as tmp:
            path=clone_ae(d,tmp)
            rows,batches=run(root,j,scene,path,contained(d,'Preview/成片.mp4'),tmp,tasks+signals)
        broken=[r for r in rows if r['state']!='pass']
        result['failures'].extend([[r['rule'],r.get('reason','未能判断')] for r in broken])
        result['pixels']=dict(state='fail' if broken else 'pass',batches=batches,observations=len(rows),
            contacts=sum('deviation_px'in r for r in rows),
            worst_px=max((r['deviation_px']for r in rows if 'deviation_px'in r),default=None),
            results=summarize(rows))
    require(verified(root,j,ver)['key']==seal['key'],'复测时交付内容发生变化')
    result.update(unchanged=True,state='fail' if result['failures'] else
                  'partial' if metadata['state']!='pass' else 'pass')
    if result['state']=='partial':result['limit']=metadata.get('limit','只有命中依据，未确认发射和换装。')
    return result
