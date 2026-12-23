import {Client} from '@modelcontextprotocol/client';
import {StdioClientTransport} from '@modelcontextprotocol/client/stdio';
import {readFileSync,writeFileSync,existsSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {resolve} from 'node:path';
const service=fileURLToPath(new URL('./dist/studio.js',import.meta.url));
const version=JSON.parse(readFileSync(new URL('./package.json',import.meta.url),'utf8')).version;
const client=new Client({name:'ae-ad-studio',version});
// Keep the SDK's restricted environment. Forward just the active profile selector.
const profileEnv=process.env.CODEX_HOME?{CODEX_HOME:process.env.CODEX_HOME}:{};
const transport=new StdioClientTransport({command:process.execPath,args:[service],stderr:'inherit',env:profileEnv});
const [command,input,out]=process.argv.slice(2);
if(out&&existsSync(out))throw Error('拒绝覆盖已有记录 '+out);
async function call(name,args){const r=await client.callTool({name,arguments:args});if(r.isError||!r.content?.length)throw Error(name+' '+JSON.stringify(r.content));return JSON.parse(r.content[0].text)}
try{
 await client.connect(transport);
 const tools=(await client.listTools()).tools.map(x=>x.name);
 const trace={version,transport:'stdio',tools,service:client.getServerVersion(),prompts:(await client.listPrompts()).prompts.map(x=>x.name)};
 const data=input?JSON.parse(readFileSync(input==='-'?0:resolve(input),'utf8').replace(/^\uFEFF/,'')):{};
 let result=trace;
 if(command==='openings'){
  const ideas=await call('get_creative_patterns',{ids:['gameplay-highlight','opening-choice','number-growth'],limit:3});
  const plan=await call('design_ae_openings',data);
  if(ideas.bundle_version!==plan.bundle_version)throw Error('知识库版本不一致');
  const runs=[];
  for(const v of plan.variants){
   const storyboard=await call('build_storyboard',{script_text:v.table,target_seconds:data.seconds??3});
   const copy=await call('check_compliance',{text:v.shots.map(x=>x.caption).join('\n'),pattern_ids:[v.pattern]});
   if(JSON.stringify(storyboard)!==JSON.stringify(v.storyboard))throw Error('分镜回读不一致');
   runs.push({code:v.code,pattern:v.pattern,issues:storyboard.issues,copy});
  }
  result={...plan,receipt:{...trace,retrieved:ideas.patterns.map(x=>x.id),runs}};
 }else if(command==='storyboard'){
  const board=await call('build_storyboard',data);
  const copy=await call('check_compliance',{text:data.script_text});
  result={...board,copy,receipt:trace};
 }else if(command==='batch'){
  const boards=[]; for (const item of data) boards.push(await call('build_storyboard',item));
  result={boards,receipt:trace};
 }else if(command==='patterns'){result=await call('get_creative_patterns',data)}
 else if(command==='notes'){result=await call('get_creative_notes',data)}
 else if(command==='handoff'){result=await call('prepare_creative_handoff',data)}
 else if(command==='compliance'){result=await call('check_compliance',data)}
 else if(command==='doctor'){
   const {patterns,...source}=await call('get_creative_patterns',{limit:1});
   const {notes,...private_notes}=await call('get_creative_notes',{limit:1});
   result={...trace,source,private_notes};
 }
 else throw Error('doctor | openings | patterns | notes | handoff | compliance | storyboard | batch   [input.json|-] [output.json]');
 if(out){writeFileSync(out,JSON.stringify(result,null,2)+'\n',{flag:'wx'}); console.log(JSON.stringify({ok:true,out,tools}))}
 else console.log(JSON.stringify(result,null,2));
}finally{await client.close()}
