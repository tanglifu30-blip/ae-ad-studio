import * as z from 'zod/v4';
import {buildStoryboard} from './storyboard.ts';
import {checkCompliance} from './compliance.ts';
import type {PatternLibrary} from './patterns.ts';

const item=z.string().trim().min(1).max(400);
export const handoffSpec=z.object({
  goal:item, script_text:z.string().trim().min(1).max(24000),
  target_seconds:z.number().positive().max(3600),
  evidence:z.array(item).max(128).default([]), open_questions:z.array(item).max(128).default([]),
  locks:z.array(item).max(64).default([]), pattern_ids:z.array(z.string().min(1).max(60)).max(100).default([]),
  mode:z.enum(['plan','produce']).default('plan')
}).strict();
export function handoff(library:PatternLibrary,a:z.infer<typeof handoffSpec>) {
  const {shots,issues,total_seconds}=buildStoryboard(a.script_text,a.target_seconds);
  const blockers:string[]=[];
  const rows=a.script_text.split(/\r?\n/).filter(line=>/^\s*\|\s*\d+\s*\|/.test(line));
  if(!shots.length||shots.length!==rows.length) blockers.push('存在无法解析的镜头');
  if(shots.some((s,i)=>!s.visual.trim()||s.no!==i+1||s.start!==(shots[i-1]?.end??0)||s.end<=s.start))
    blockers.push('镜号、画面或时段不连续');
  if(Math.abs(total_seconds-a.target_seconds)>1e-6) blockers.push('时长与交付区间不一致');
  if(a.pattern_ids.some(x=>!library.byId(x))) blockers.push('创意编号不在当前知识库');
  if(!a.evidence.length) blockers.push('缺少素材或玩法依据');
  if(a.open_questions.length) blockers.push('仍有影响制作的未决事项');
  if(issues.some(x=>x.includes('念不完'))) blockers.push('需压缩口播');
  const risk=checkCompliance(a.script_text);
  if(risk.some(x=>x.level==='高'))blockers.push('存在待处理的高风险文案');
  const next=a.mode==='plan'?'stop':blockers.length?'video-creative':'ae-production';
  return {schema:'ae-ad-studio/creative-handoff-1',owner:'video-creative',mode:a.mode,next,
    goal:a.goal,pattern_ids:a.pattern_ids,bundle_version:library.version,shots,total_seconds,
    evidence:a.evidence,locks:a.locks,open_questions:a.open_questions,issues,risk,blockers,
    notice:'只做数据预检，不授权制作、定稿或投放。素材与承诺仍需对照原件。'};
}
