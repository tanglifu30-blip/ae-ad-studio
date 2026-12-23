import * as z from 'zod/v4';
import type {PatternLibrary} from './patterns.ts';
import {checkCompliance} from './compliance.ts';
import {buildStoryboard} from './storyboard.ts';
const short=z.string().trim().min(1).max(64).regex(/^[^|\r\n]+$/);
const point=z.number().int().min(0);
export const parameters=z.object({
 title:short,fps:z.string().regex(/^[1-9]\d*(\/[1-9]\d*)?$/),frames:point.positive(),seconds:z.number().min(2).max(10).default(3),
 return_to:short,join_frame:point.optional(), count:z.number().int().min(1).max(3).default(3),
 threat:z.object({name:short,place:short,action:short,begin:point,impact:point}).optional(),
 choices:z.object({options:z.tuple([short,short]),outcome:short,action:point}).optional(),
 growth:z.object({unit:short,values:z.array(z.object({label:short,at:point})).min(2).max(5)}).optional()
}).strict();
type Input=z.infer<typeof parameters>;
export function plan(library:PatternLibrary,a:Input) {
 const [num=0,den=1]=a.fps.split('/').map(Number),fps=num/den;
 const N=Math.round(fps*a.seconds),join=a.join_frame??N;
 function ensure(q:unknown,why:string){if(!q)throw new Error(why)}
 ensure(fps>0 && fps<=240 && N>=24 && N<a.frames && join<=N && join>=Math.ceil(.67*N),'需预留回接时间，并在原片范围内');
 const variants:Record<string,unknown>[]=[];
 const sec=(n:number)=>Number((n/fps).toFixed(8));
 type Cue=[number,string,string,string,number|null];
 function add(code:string,pattern:string,name:string,layout:string,steps:Cue[]){
  const p=library.byId(pattern); if (!p) throw Error('缺少创意条目 '+pattern);
  const shots=steps.map(([f,kind,visual,caption,source_frame],i)=>({no:i+1,f,t:steps[i+1]?.[0]??N,kind,visual,caption,source_frame}));
  ensure(shots[0]?.f===0&&shots.every(x=>x.t>x.f&&x.f>=0&&x.t<=N&&(x.source_frame===null||x.source_frame<a.frames)),'镜头时间或取材帧越界');
  const table=['| 镜号 | 时间 | 画面 | 口播 | 字幕 |','|---|---|---|---|---|',...shots.map(x=>['',x.no,sec(x.f)+'-'+sec(x.t)+'s',x.visual,'—',x.caption||'—',''].join('|'))].join('\n');
  const storyboard=buildStoryboard(table,a.seconds);ensure(storyboard.shots.length===shots.length,'分镜未完整解析');
  const captions=shots.map(x=>x.caption).filter(Boolean);
  variants.push({code,name,layout,pattern:p.id,method:p.name,hook:p.flow.hook,decision:p.flow.decision,risks:p.risks,shots,table,storyboard,copy_checks:checkCompliance(captions.join('\n'))});
 }
 const beat=(t:number)=>Math.round(N*t);
 if(a.threat){
  const h=a.threat;
  ensure(h.begin<h.impact && h.impact<a.frames,'原片中没有这段威胁镜头');
  add('A','gameplay-highlight','危机倒叙','先放重击，再把选择权交回玩家',[
   [0,'charge',h.name+'逼近，压低镜头，以'+h.place+'与怪群衬托体型',h.name+'来了',h.begin],
   [beat(.32),'impact',h.action+'，落点放出冲击波，画面闪切','',h.impact],
   [beat(.45),'return','切回游戏开局，从近景拉回'+a.return_to,'',beat(.45)]]);
 }
 if(a.choices){
  const q=a.choices,[l,r]=q.options;
  ensure(l!==r && q.options.includes(q.outcome)&&q.action<a.frames,'选项、结果或动作不符');
  add('B','opening-choice','武器抉择','双向对位，决策后让选中的颜色接入门光',[
   [0,'duel',l+'与'+r+'对向入场，用冷暖色建立选择','你选哪把？',null],
   [beat(.32),'choose','聚焦'+q.outcome+'，另一侧让位，选中一侧闪出金光','',q.action],
   [beat(.52),'return','接入游戏画面，按原片选择'+q.outcome+'，'+a.return_to,'',beat(.52)]]);
 }
 if(a.growth){
  const g=a.growth,count=g.values.length;
  ensure(new Set(g.values.map(v=>v.label)).size===count&&g.values.every((v,i)=>v.at<a.frames&&(i===0||v.at>g.values[i-1]!.at)),'成长节点必须有不同的读数和递增的原片帧');
  const beats:Cue[]=g.values.map((v,i)=>[beat(.64*i/count),'stage','游戏画面只展示有证据的阶段 '+v.label+g.unit,v.label+g.unit,v.at]);
  beats.push([beat(.64),'return','回到游戏开局，'+a.return_to,'',beat(.64)]);
  add('C','number-growth','火力预演','相同中轴，连续硬切，读数跟随已知玩法',beats);
 }
 ensure(variants.length>=a.count,'素材证据不足，请减少独立方向或补充已核实的动作');
 return {schema:'ae-ad-studio/openings-1',title:a.title,bundle_version:library.version,rate:a.fps,frames:a.frames,change:[0,N],protect:[N,a.frames],join_frame:join,original_audio:true,variants:variants.slice(0,a.count)};
}