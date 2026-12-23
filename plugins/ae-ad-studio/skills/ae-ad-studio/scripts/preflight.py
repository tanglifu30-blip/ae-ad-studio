"""Preflight public timeline data without changing existing projects."""
from core import Problem, require

def layout(doc,j,*,fix=False):
    from text_guard import guard
    return guard(doc,j,fix=fix)

def measure(doc):
    # Estimate the regions only after explicit visibility requests have been applied.
    from auto_visual import apply_auto_visual
    try:
        count=apply_auto_visual(doc)
        return dict(generated=count,scope='sampling only')
    except Problem as exc:
        return dict(error=str(exc),generated=0)

def inspect_intro(spec,plan,base,j,*,fix=False):
    from creative_bridge import join
    from text_guard import guard
    content=join(spec,plan,base,j)
    heads=[row['head'] for row in spec['outputs'].values()]
    def run(update):
        return guard(content,j,fix=update,heads=heads,join_frame=plan.get('join_frame',content['cut']))
    result=run(fix)
    if fix and result['ok']:
        index={c['id']:c for c in content['comps']}
        for c in spec['comps']:
            accepted=index[c['id']]['layers']
            require(len(c['layers'])==len(accepted),'生成层需要人工复核')
            for source,actual in zip(c['layers'],accepted):
                if 'text' not in source:continue
                for key in ('p','font_size','stroke_width'):
                    if key in actual:source[key]=actual[key]
        content=join(spec,plan,base,j)
        final=run(False)
        require(final['ok'],'文字修订未通过二次检查 '+str(final['issues'][:3]))
    return content,result
