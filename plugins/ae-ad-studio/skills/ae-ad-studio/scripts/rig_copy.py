"""Create one standalone expression-linked copy. Never open the artist's AEP or write its project tree."""
from core import absolute,contained,link,require,read,sha,write,dump,copynew,VERSION
from pathlib import Path
from armory import only
from live import compile_live
from engagement import load_case
from lifecycle import verified
from ae_host import native,render
from rules import evaluate
import tempfile

def destination(where,out):
    src=absolute(where);dest=absolute(out)
    require(dest.resolve()==dest and dest.parent.resolve()==dest.parent and not link(dest)and
            not dest.exists()and not dest.is_relative_to(src.resolve())and dest.parent.is_dir()
            and not src.resolve().is_relative_to(dest),'请指定原项目以外、上级目录存在的全新本机目录。绝不覆盖或复用目录')
    return contained(dest.parent,dest.name)

def instructions(data,j):
    live=data['live'];notes=[]
    if live.get('switch_tracks'):
        notes.append('在首个持枪层按 E，移动「武器档位」的保持关键帧。序号由 1 开始，发射时锁定弹型。原先安排的发射次数和时刻继续保留。')
    if live.get('volleys'):
        notes.append('在角色和目标层按 P 改位置，枪口和弹道会跟随。弹道原有曲线仍可编辑。受击对象、命中偏移在弹道层设置。受击层可勾选「定点爆炸」锁住命中位置。')
    if live.get('facing'):
        notes.append('在身体或正向轨迹层按 P 改路线，缩放表达式会随横移改变方向。正面纵深角色要保留「原始透视路线」和「路线变更（自动）」作为参照。翻转只改变已有画面的左右，不生成侧面原画。')
    if live.get('terminals'):
        notes.append('分段工程同时保留发射段与命中末段。未配对的发射保留原始远点。已配对的弹幕整体响应目标位移，同组多枚弹芯仍共享原始队形。')
    if live.get('shared_volleys'):
        notes.append('共有 '+str(live['shared_volleys'])+' 组发射打中多个目标。每个分支在分出时继承主弹幕位移，之后只跟随自己的受击对象。在图层索引的开火组看所有分支，在单个命中处看它自己的来源。')
    if live.get('inferred_links'):
        notes.append('有 '+str(live['inferred_links'])+' 组关系按时间和位置推定。受击对象的原图层和命中时刻来自已核验的工程。')
    if data.get('formations'):
        gap=data['formations']
        notes.append('已重开工程复核 '+str(gap['frames'])+' 个队形帧。多人一起横移时可先选中同级位置层整体移动，再单独微调。验收用的队形范围不限制之后的路径编辑。')
    if data.get('focus'):
        notes.append('到「05 控制」打开「'+data['focus']['name']+'」。这里仅显示预选角色和关联层。请在原战场或角色合成改关键帧，在这个窗口看结果。轻量合成不进入 MASTER。密集镜头先用二分之一分辨率短循环。整片回 MASTER，查看缩放选「适合」，预览分辨率先选四分之一。注意放大率与预览分辨率是两个控件。交付仍按完整画幅导出。')
    notes.append('按两次 E 定位表达式。用表达式等号开关临时查看底层关键帧。改名、删除目标、修改嵌套时钟或新增弹幕需要检查依赖。跨电脑复制请保留整个 AE 目录。')
    return '# 可编辑联动副本\n\n打开 AE/Master.aep 里的 MASTER。时间轴从第 0 帧开始，共 '+str(j['frames'])+' 帧。\n\n'+'\n\n'.join(notes)+'\n'

def convert(where,ver,out,*,rules=None,bindings=None,preview=False):
    from followup import workspace
    from layer_index import generate
    from actors import merge
    dest=destination(where,out)
    root,j,d,doc,seal,history=load_case(where,ver,rules)
    require('live'not in doc.get('review',{}),'此工程已绑定过实时表达式，需要从未绑定输入开始')
    spec=read(bindings)if bindings else dict(seal=seal['key'],options={})
    only(spec,'seal options facing','副本绑定')
    require(spec.get('seal')==seal['key'],'绑定规则与交付指纹不符')
    review=doc.setdefault('review',{})
    if 'facing'in spec:merge(review,{'facing':spec['facing']})
    review['live']=spec['options']
    report=evaluate(doc)
    require(not report['failures'],'请先排除原始轨道错误 '+str(report['failures'][:4]))
    plan=compile_live(doc)
    require(plan and plan['items'],'未找到可绑定的轨道')
    assets=read(d/'inputs.json');fixed=sha(d/'AE/Master.aep')
    dest.mkdir()
    ae=contained(dest,'AE');ae.mkdir()
    for rel,h in assets.items():
        copied=copynew(contained(d,'AE/Media/'+rel),contained(ae,'Media/'+rel))
        require(sha(copied)==h,'副本素材字节不符')
    source=copynew(contained(d,'AE/Master.aep'),contained(ae,'Unlinked.aep'))
    require(sha(source)==fixed,'复制工程不一致')
    with tempfile.TemporaryDirectory(prefix='ae-native-links-')as directory:
        tmp=absolute(directory);workspace(j,tmp)
        result=native(tmp,ae,doc,j,from_copy=source)
        aep=contained(ae,'Master.aep')
        require(result['original_sha256']==sha(aep)and source.parent==ae and source.resolve()==source and sha(source)==fixed,'独立副本或输入发生异常变化')
        source.unlink()
        for rel,h in assets.items():
            require(sha(contained(ae,'Media/'+rel))==h,'保存后素材发生变化')
        write(contained(dest,'使用说明.md'),instructions(result,j),new=True)
        index=None
        if preview:
            render(tmp,aep,contained(dest,'成片.mp4'),j)
            index=generate(contained(dest,'图层索引.html'),j,doc,result,report,base='./',overview='./',standalone=True)
    require(fixed==sha(d/'AE/Master.aep')and verified(root,j,ver)['key']==seal['key'],'原版本校验未通过')
    receipt=dict(version=VERSION,source_version=ver,seal=seal['key'],source_sha256=fixed,source_unchanged=True,
                 source_package=history,assets=assets,verified_after_save=True,bindings_sha256=sha(bindings)if bindings else None,
                 rules_sha256=sha(rules)if rules else None,native=result,index=index)
    dump(contained(dest,'联动校验.json'),receipt,new=True)
    return dict(aep=str(aep),receipt=str(dest/'联动校验.json'),index=index,live=result['live'],source_unchanged=True)
