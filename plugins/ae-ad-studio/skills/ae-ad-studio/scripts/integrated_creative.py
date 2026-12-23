"""Entry point from the existing AE command line into the local creative MCP.
The service returns data. Only the existing, locally installed AE writers can run AE.
"""
from core import *
from creative_bridge import board_to_layers,checked_plan

PLUGIN=HOME.parents[2]
CLI=PLUGIN/'creative/server/cli.mjs'
def dispatch(task,input_path=None,output=None,project_info=None):
    require(task in ['doctor','patterns','openings','storyboard','batch','notes','handoff','compliance'],'未知创意动作')
    node=shutil.which('node')
    require(node and CLI.is_file(),'找不到本机 Node.js 或创意服务')
    version=run([node,'--version']).strip()
    require(tuple(map(int,version.lstrip('v').split('.')[:2]))>=(22,13),'需要 Node.js 22.13 或更高版本')
    args=[node,CLI,task]
    if input_path:
        source=absolute(input_path)
        require(source.is_file() and source.suffix.lower()=='.json','输入应为已有的 JSON 文件')
        args.append(source)
    else:require(task in ['doctor','patterns','notes'],'需要 --input')
    if output:
        dest=absolute(output)
        require(dest.suffix.lower()=='.json' and not dest.exists() and not dest.is_symlink(),'请指定新的输出 JSON')
    data=json.loads(run(args,cwd=PLUGIN,timeout=180))
    svc=data if task=='doctor' else data.get('receipt',{})
    if task not in ('patterns','notes','handoff','compliance'):
        require(svc['transport']=='stdio' and svc['service']==dict(name='ae-creative',version=VERSION),'本地创意 MCP 版本不匹配')
    if task=='doctor':
        data.update(runtime=version,ae=doctor())
        data['ready']={'get_creative_patterns','check_compliance','build_storyboard','design_ae_openings','get_creative_notes','prepare_creative_handoff'} <= set(svc['tools'])
    if project_info:
        j=read(absolute(project_info))
        if task=='openings':checked_plan(data,j)
        elif task=='storyboard':
            data['ae_draft']=board_to_layers(data,j['rate'],j['width'],j['height'],limit=j['frames'])
            data['ae_draft'].update(project=j['id'],rate=j['rate'])
        else:raise Problem('仅开头设计和分镜转换接受项目描述')
    if output:
        dest.parent.mkdir(parents=True,exist_ok=True)
        dump(dest,data,new=True)
        return {'saved':str(dest),'sha256':sha(dest),'task':task,'service':svc.get('service'),'variants':len(data.get('variants',[])),
                'shots':len(data.get('shots',[])),'advisories':data.get('issues',[]),'editable_draft':'ae_draft'in data}
    return data
