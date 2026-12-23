"""Local CLI used by the Codex skill. Arguments are paths and data, never executable commands."""
from core import *
import argparse, sys

def interval(s):
    try:
        a,b=map(int,s.split(':'))
        if not 0<=a<b:raise ValueError()
        return a,b
    except ValueError as ex:raise argparse.ArgumentTypeError('帧区间采用 起点:终点，终点不含')from ex

def parser():
    p=argparse.ArgumentParser(description='AE 自动化买量视频系统 · 本机工作流')
    p.add_argument('--version',action='version',version=VERSION)
    commands=p.add_subparsers(dest='command',required=True)
    def route(key,help,*,workspace=True,version=False,plan=False):
        s=commands.add_parser(key,help=help,description=help)
        if workspace:s.add_argument('--project',required=True,help='单个项目根目录')
        # Old launchers may still supply these switches. They are intentionally discarded.
        for option in ('--remaining','--stop-below'):
            s.add_argument(option,help=argparse.SUPPRESS,default=argparse.SUPPRESS)
        if version:s.add_argument('--version',required=True,help='自定义唯一工程版本编号')
        if plan:
            s.add_argument('--plan',required=True,help='时间轴 JSON 路径')
            s.add_argument('--media',help='素材目录，默认使用当前项目 media')
        return s
    s=route('adopt','从可信 AEP 建立独立原生副本和只读索引，可在副本改字、交付',workspace=False)
    for key in ('aep','media','ref','comp','out'):s.add_argument('--'+key,required=True)
    s.add_argument('--edit-comp')
    s.add_argument('--layer',type=int,help='AE 原生图层编号，从 1 开始')
    s.add_argument('--text')
    s.add_argument('--fit',action='store_true',help='按原文字范围缩小新字')
    s.add_argument('--deliver',action='store_true',help='用参考片的整轨原声，从独立解压目录渲染并出具对照')
    s=route('updates','本机 GitHub 默认源的可选升级',workspace=False)
    s.add_argument('action',choices=['enable','disable','check','status'])
    s.add_argument('--agree',action='store_true')
    route('doctor','检查本机 Python、FFmpeg、AE 环境',workspace=False)
    s=route('creative','通过本机 MCP 设计多版开头、整理分镜与检查文案',workspace=False)
    s.add_argument('action',choices=['doctor','patterns','openings','storyboard','batch','notes','handoff','compliance'])
    s.add_argument('--input',help='素材事实或脚本 JSON')
    s.add_argument('--output',help='另存新 JSON，默认把结果返回对话')
    s.add_argument('--project-info',help='项目描述 JSON，核对开头的帧数或生成分镜图层草稿')
    s=route('analyze','仅分析参考片和素材，输出分镜与素材准备单')
    s.add_argument('--ref',required=True)
    s.add_argument('--title',default='')
    s.add_argument('--assets',action='append',default=[],metavar='ROLE=PATH')
    route('status','列出本项目版本、定稿与待处理工作区')
    s=route('catalog','登记 ZIP、目录或单张素材，不改动原件')
    s.add_argument('--role',required=True);s.add_argument('--source',required=True)
    s=route('asset-frames','先取出动作的首帧、中帧、末帧核实人物和动作')
    s.add_argument('--role',required=True);s.add_argument('--index',nargs='+',type=int,required=True);s.add_argument('--label',required=True)
    s.add_argument('--temporary',action='store_true',help='仅用于试选，登记为可清理取样')
    s=route('stage','选取一组素材到 media，校验后生成素材记录')
    s.add_argument('--role',required=True);s.add_argument('--index',required=True,type=int)
    s.add_argument('--member',type=int,help='可选，只将组内某一张导入为静态图，从 0 开始')
    s.add_argument('--asset',required=True);s.add_argument('--loops',type=int,default=1)
    s.add_argument('--sequence-use',choices=('original','action','exit','custom'),help='完整序列默认保护原帧，action 保护整段动作，exit 还要求退场接管。custom 仅在用户另有要求时使用')
    s.add_argument('--drawn-facing',choices=('left','right'),help='登记原画中脸朝向的一侧，自动检查外层预合成的全部实例')
    s=route('frames','在指定帧提取原始分辨率取样图')
    s.add_argument('--at',required=True,type=int,nargs='+')
    s.add_argument('--label',type=name,required=True)
    s.add_argument('--version',help='可选，改为取样已交付版本')
    s.add_argument('--temporary',action='store_true',help='仅用于看动作，登记为可清理取样')
    s=route('track','跟踪目标并压缩为位置键')
    s.add_argument('--label',required=True);s.add_argument('--interval',type=interval,required=True)
    s.add_argument('--box',nargs=4,type=int,required=True,metavar=('X','Y','W','H'))
    s.add_argument('--tolerance',type=float,default=1.5);s.add_argument('--pin',action='append',default=[],type=int)
    s.add_argument('--search',type=float,default=.8)
    s.add_argument('--correct',action='append',nargs=3,type=float,default=[],metavar=('FRAME','CX','CY'),help='在可见帧重设跟踪中心和模板，可重复')
    s.add_argument('--occluded',action='append',type=interval,default=[],help='标出遮挡区间，保留上一位置待复核')
    s.add_argument('--guard',help='按目标和遮挡物颜色约束跟踪身份的 JSON')
    s.add_argument('--seed-frame',type=int,help='同一位置的清晰模板帧')
    s=route('camera','按单镜头全局运动估计 AE 镜头位置、缩放、旋转键')
    s.add_argument('--label',required=True);s.add_argument('--interval',type=interval,required=True)
    s.add_argument('--tolerance',type=float,default=1.5);s.add_argument('--pin',action='append',type=int,default=[])
    s.add_argument('--anchor',nargs=4,type=int,metavar=('X','Y','W','H'),help='静止背景区域，启用相对首帧的平移跟踪')
    s.add_argument('--max-shift',type=int,default=20,help='背景搜索半径，需大于最大位移')
    route('check','预检素材、图层与声明的画面规则',version=True,plan=True)
    s=route('repair','生成可复查的新时间轴草稿，保留原稿及工程',version=True,plan=True)
    s.add_argument('--out',required=True,help='specs 内新的 JSON 文件名')
    s=route('rough','试做抽帧、片段或全片，不产生工程版本',plan=True)
    s.add_argument('--label',type=name,required=True)
    mode=s.add_mutually_exclusive_group()
    mode.add_argument('--at',nargs='+',type=int)
    mode.add_argument('--interval',type=interval)
    route('build','构建并重开可编辑的 AE 工程',version=True,plan=True)
    s=route('render','在独立副本上渲染指定帧段',version=True)
    s.add_argument('--interval',type=interval,required=True);s.add_argument('--comp',default='MASTER')
    s=route('inspect-aep','只读检查用户指定的现有工程',workspace=False)
    s.add_argument('--aep',required=True)
    s=route('publish','搬迁验证、AE 渲染、比较、打包到项目本地',version=True)
    s.add_argument('--previous');s.add_argument('--interval',type=interval,action='append',default=[])
    s.add_argument('--allow',action='append',default=[]);s.add_argument('--full-scope',action='store_true')
    s=route('actors','检查原序列、场景内转身、退场和附属层，可在副本中复开 AE 与测量可见画面',version=True)
    s.add_argument('--rules',help='可选。只读追加 sprites 和 facing 规则')
    s.add_argument('--native',action='store_true',help='独立副本复开，检查实际序列属性与每帧方向')
    s.add_argument('--pixels',action='store_true',help='实测原帧与成片、无前景遮挡的队列')
    s=route('combat','只读核对换装、枪口、飞行与命中，按需在副本中做独立关层',version=True)
    s.add_argument('--rules',help='仅可追加与本版封存值匹配的规则')
    s.add_argument('--pixels',action='store_true',help='实测发射、飞行、受击与状态采样，区分同帧目标')
    s=route('rig-copy','从已核验的工程复制并绑定实时表达式，输出必须在项目外部',version=True)
    s.add_argument('--out',required=True,help='新建副本目录，禁止覆盖或回写源项目')
    s.add_argument('--rules',help='可选，带封存指纹的战斗补测规则')
    s.add_argument('--bindings',help='可选，绑定关系、透视朝向及来源封存指纹')
    s.add_argument('--preview',action='store_true',help='附加 AE 全片渲染和离线联动索引')
    s=route('layers','从交付清单生成本版本地离线图层索引，不写入已封存目录',version=True)
    s.add_argument('--rules',help='相同封存值的可选补测规则')
    s.add_argument('--out',help='项目 analysis 内的新 HTML 文件名，禁止覆盖')
    route('verify','复核交付清单、全部素材和校验记录',version=True)
    s=route('audit','只读复测已交付版，重新解码视频、原声、位置和事件',version=True)
    s.add_argument('--rules',help='附加测量 JSON，不能移除或替换原验收项')
    s.add_argument('--details',action='store_true',help='包含每个位置采样点，默认只打印摘要')
    s=route('recheck','为 Codex 收齐疑点画面，按绑定试修并用隔离 AE 全片复测')
    inputs=s.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--version',help='以交付时的画面和时间轴为基线')
    inputs.add_argument('--plan',help='试做稿路径，先从时间轴渲染基线')
    s.add_argument('--media',help='试做稿的素材目录')
    s.add_argument('--rules',help='附加测量和第二种分割条件')
    s.add_argument('--adjust',help='指定可修的图层、范围、位移上限及辅助证据')
    s.add_argument('--interval',type=interval,action='append',default=[],help='额外逐帧检查的画面，可重复')
    s.add_argument('--out',required=True,help='新的证据目录，保留 AEP 原件')
    s.add_argument('--detail',nargs='+',type=int,default=[],help='另取指定帧的原尺寸横向对照，可看清全局与边缘')
    s.add_argument('--temporary',action='store_true',help='仅对本项目只读交付版复核登记，清理时保留用户选定版的取证资料')
    s.add_argument('--keep-video',action='store_true',help='保留通过复测的修正试片和原声对照')
    s=route('conclude','核对 Codex 的逐条判读与证据，保留初测和未测原因')
    s.add_argument('--review',required=True,help='本轮 recheck 目录')
    s.add_argument('--decisions',required=True,help='本轮逐帧判读 JSON')
    s=route('approve','只登记用户明确指定的定稿版本',version=True)
    s.add_argument('--confirm',required=True)
    route('cleanup-plan','只读列出淘汰项、保护项和空间估算')
    s=route('cleanup','按已授权的清单处理，原生复开并检查选定版本',version=True)
    s.add_argument('--receipt',required=True);s.add_argument('--confirm',required=True)
    return p

def proof_frames(root,j,args):
    from analysis import reference
    frames=sorted(set(args.at))
    require(1<=len(frames)<=96 and 0<=frames[0]<=frames[-1]<j['frames'],'取样超出范围或超过每批 96 张')
    if args.version:
        from lifecycle import verified
        verified(root,j,args.version)
        src=contained(root,'versions/'+name(args.version)+'/Preview/成片.mp4')
    else:src=reference(root,j)
    from lifecycle import sample_folder,own
    dest=sample_folder(root,'frames',args.label,args.temporary)
    expr='+'.join(f'eq(n,{f})'for f in frames)
    ff('-i',src,'-vf',"select='"+expr+"'",'-fps_mode','passthrough','-frames:v',len(frames),'-start_number',0,dest/'pick-%04d.png')
    names=[]
    for i,f in enumerate(frames):
        out=dest/f'F{f:05}.png'
        (dest/f'pick-{i:04}.png').rename(out);names.append(str(out))
    if args.temporary:own(root,dest,'sample')
    return {'source':str(src),'width':j['width'],'height':j['height'],'files':names,'temporary':args.temporary}

def execute(args):
    cmd=args.command
    if cmd=='adopt':
        from native_intake import intake
        info=intake(args.aep,args.media,args.ref,args.comp,args.out,edit_comp=args.edit_comp,
                    layer=args.layer,text=args.text,fit=args.fit)
        if args.deliver:
            from delivery import deliver_native
            info['delivery']=deliver_native(absolute(args.out),absolute(args.ref),args.comp,info)
        return info
    if cmd=='updates':
        from updates import manage
        return manage(args.action,args.agree)
    if cmd=='doctor':
        result=doctor()
        if sys.version_info>=(3,11):
            from updates import manage
            result['updates']=manage('check')
        return result
    if cmd=='creative':
        from integrated_creative import dispatch
        return dispatch(args.action,args.input,args.output,args.project_info)
    if cmd in ('analyze','inspect-aep'):
        if cmd=='analyze':
            from analysis import analyze
            return analyze(args.project,args.ref,args.title,args.assets)
        from ae_host import probe_aep
        with tempfile.TemporaryDirectory(prefix='ae-inspection-')as base:
            temp=absolute(base)
            dump(temp/'project.json',dict(format=FORMAT,id=uuid.uuid4().hex))
            return probe_aep(temp,args.aep)
    root,j=project(args.project,cmd in ('check','repair','track','frames','recheck','conclude') and not (cmd=='frames' and args.version))
    v=getattr(args,'version',None)
    if v:name(v)
    if cmd=='status':
        versions=[]
        for p in sorted((root/'versions').iterdir()):
            info=contained(root,'versions/'+p.name+'/state.json')
            if info.is_file():
                state=read(info)
                versions.append([p.name,state.get('stage')if state.get('id')==j['id']else 'external'])
            else:versions.append([p.name,'unregistered'])
        stamp=contained(root,'approval.json')
        return dict(title=j['title'],frames=j['frames'],size=[j['width'],j['height']],fps=j['fps'],
             versions=versions,approved=read(stamp)['version']if stamp.is_file()else None,working=[p.name for p in(root/'.work').iterdir()])
    if cmd=='catalog':
        from analysis import catalog
        return catalog(root,args.role,args.source)
    if cmd=='asset-frames':
        from analysis import asset_preview
        return asset_preview(root,args.role,args.index,args.label,args.temporary)
    if cmd=='stage':
        from analysis import stage
        return stage(root,args.role,args.index,args.asset,args.loops,args.member,args.sequence_use,args.drawn_facing)
    if cmd=='frames':return proof_frames(root,j,args)
    if cmd=='camera':
        from tracking import camera_track
        return camera_track(root,args.label,*args.interval,args.tolerance,args.pin,args.anchor,args.max_shift)
    if cmd=='track':
        from tracking import track
        require(all(args.interval[0]<=f<args.interval[1]for f in args.pin),'固定关键帧超出区间')
        return track(root,args.label,*args.interval,args.box,args.tolerance,args.pin,args.search,args.correct,args.occluded,
                     read(args.guard)if args.guard else None,args.seed_frame)
    if cmd in ('check','repair'):
        from ae_host import validate_sources
        from timeline import normalize
        from rules import evaluate,repair
        doc=normalize(root,j,read(args.plan),v)
        from preflight import layout,measure
        result={'before':evaluate(doc),'text_before':layout(doc,j)}
        baseline=result['text_before']
        if cmd=='repair':
            require(len(safe_parts(args.out))==1 and args.out.lower().endswith('.json')and not args.out.lower().startswith('source-'),'写入 specs 内新的 JSON 文件名')
            doc,log=repair(doc)
            result['changes']=log
            baseline=layout(doc,j,fix=True)
        result['text']=baseline
        result['automatic_regions']=measure(doc)
        metrics,media=validate_sources(root,j,doc,absolute(args.media or root/'media'))
        result.update(structure=metrics,files=len(media),checks=evaluate(doc))
        if not baseline['ok']:result['checks']['failures'].append(['text',baseline['issues'][:8]])
        if result['automatic_regions'].get('error'):
            result['checks']['failures'].append(['regions',result['automatic_regions']['error']])
        if 'live'in doc.get('review',{})and not result['checks']['failures']:
            from live import compile_live
            result['live']=compile_live(doc)['summary']
        if cmd=='repair':
            out=contained(root,'specs/'+args.out);dump(out,doc,new=True)
            result['candidate']=str(out)
        return result
    if cmd=='rough':
        from ae_host import rough
        return rough(root,args.plan,args.label,args.media,args.at,args.interval)
    if cmd=='build':
        from ae_host import build
        return build(root,args.plan,v,source=args.media)
    if cmd=='render':
        from ae_host import range_render
        return range_render(root,v,*args.interval,comp=args.comp)
    if cmd=='publish':
        from delivery import publish
        require(args.previous or not (args.allow or args.interval or args.full_scope),'修订范围须指定上个版本')
        require(not (args.full_scope and (args.allow or args.interval)),'局部修改与全片修改不可同时启用')
        return publish(root,v,previous=args.previous,allowed=args.interval,changes=args.allow,full_scope=args.full_scope)
    from lifecycle import approve,clear,retention,verified
    if cmd=='actors':
        from actors import inspect_version
        return inspect_version(root,v,args.rules,args.native,args.pixels)
    if cmd=='combat':
        from engagement import inspect_version
        return inspect_version(root,v,args.rules,args.pixels)
    if cmd=='rig-copy':
        from rig_copy import convert
        return convert(root,v,args.out,rules=args.rules,bindings=args.bindings,preview=args.preview)
    if cmd=='layers':
        from layer_index import export
        return export(root,v,args.rules,args.out)
    if cmd=='audit':
        from audit import remeasure,brief
        result=remeasure(root,v,args.rules)
        if not args.details:result['measured']=brief(result['measured'])
        return result
    if cmd=='recheck':
        from followup import review
        return review(root,j,args.out,version=v,plan=args.plan,rules=args.rules,bindings=args.adjust,extra=args.interval,
                      media=args.media,keep_video=args.keep_video,detail=args.detail,temporary=args.temporary)
    if cmd=='conclude':
        from casebook import conclude
        return conclude(root,j,args.review,args.decisions)
    if cmd=='verify':
        from audit import brief
        from lifecycle import package_receipt
        seal=verified(root,j,v)
        folder=contained(root,'versions/'+v)
        qa=read(folder/'checks.json')
        from casebook import guidance
        measured=qa.get('measured')or{}
        follow=guidance(measured.get('screen',[]),qa['picture'],qa.get('compare'),measured.get('sound'))
        if qa.get('manual_review_required') and not follow['required']:
            follow.update(required=True,action='recheck',objects=['原交付的复核要求'])
        return dict(version=v,unchanged=True,files=len(seal['files']),aep_sha256=seal['files']['AE/Master.aep'][1],
                    dependencies=len(read(folder/'inputs.json')),live_package=package_receipt(folder,seal.get('diagnostics',[])),last_ae_test=qa['package']['test'],
                    index=qa.get('layer_index'),combat=qa['structural'].get('combat',{}).get('state','not_recorded'),
                    measured=brief(qa.get('measured')),diagnostics=seal.get('diagnostics',[]),locked_sidecars=seal.get('locked_sidecars',[]),
                    picture=qa['picture'],not_declared=qa['structural']['not_declared'],manual_review=follow['required'],codex_review=follow)
    if cmd=='approve':return approve(root,v,args.confirm)
    if cmd=='cleanup-plan':return retention(root)
    if cmd=='cleanup':return clear(root,v,args.receipt,args.confirm)
    raise Problem('未知命令')

def main(argv=None):
    args=parser().parse_args(argv)
    RENDER_RETRIES.clear()
    SCRATCH_WARNINGS.clear()
    try:
        result=execute(args)
        ok=not (args.command in ('check','repair')and result['checks']['failures'])
        if args.command=='rough':ok=not result['failures']
        if args.command=='doctor':ok=result['ready']
        if args.command=='creative' and args.action=='doctor':ok=result.get('ready',False)
        if args.command=='inspect-aep':ok=not result['missing']
        if args.command=='cleanup':ok=result['complete']
        if args.command in ('actors','combat'):ok=result['state']!='fail'
        if args.command=='audit':ok=result['status']!='fail'
        if args.command=='recheck':ok=not result['blocking']
        if args.command=='conclude':ok=result['state']=='reviewed'
        payload={'ok':ok,'command':args.command,'data':result}
        if RENDER_RETRIES:payload['render_retries']=RENDER_RETRIES
        if SCRATCH_WARNINGS:
            payload['pending_cleanup']=SCRATCH_WARNINGS
            if args.command=='cleanup':
                ok=False
                result['complete']=False
                payload['ok']=False
        print(pack(payload),end='')
        return 0 if ok else 2
    except (OSError,ValueError,KeyError,IndexError,TypeError,RuntimeError,ImportError,subprocess.SubprocessError,EOFError)as e:
        failure={'ok':False,'command':args.command,'error':str(e),'type':type(e).__name__}
        if RENDER_RETRIES:failure['render_retries']=RENDER_RETRIES
        print(pack(failure),end='')
        return 2
if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())

