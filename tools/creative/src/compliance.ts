// 合规检查：确定性的关键词规则，只做初筛，不能代替平台审核和法务意见。
// 规则只收两类有依据的：广告法绝对化用语（docs/01 第 2 节），以及套路库 risks 和第一轮盲评里
// 被点名的写法。巨量引擎、腾讯广告的游戏审核细则拿到后再补（docs/03 P1）。
import type { Pattern } from "./patterns.ts";

export type Rule = {
  id: string;
  type: string;           // 和套路 risks.type 同一套分类
  level: "高" | "中" | "低";
  pattern: RegExp;
  advice: string;
  basis: string;          // 规则依据，给用户看
};

const AD_LAW = "广告法禁止绝对化用语；市场监管总局《广告引证内容执法指南》规定了豁免边界（docs/01 第 2 节）";
const PATTERNS = "套路库 risks";
const EVAL_V1 = "第一轮盲评：评审判为不可证实（eval/outputs-v1/解盲结果_Codex.md）";

export const RULES: Rule[] = [
  { id: "absolute-top", type: "极限词", level: "高", pattern: /(全网|全国|全球|史上|行业|业界)?(最强|最好玩|最好|最佳|最高|最低|最大|第一|顶级|No\.?1|TOP ?1)/gi,
    advice: "改成具体、可证明的描述，或改成个人口吻（「我最近最常打开的」）。排名如果是游戏内角色设定，要让人看得出是剧情", basis: AD_LAW },
  { id: "absolute-only", type: "极限词", level: "中", pattern: /(唯一|独家|首个|首款|绝无仅有|万能|100%|百分之百|永久|零风险)/g,
    advice: "需要有可公开的依据；没有就删掉", basis: AD_LAW },
  { id: "official-claim", type: "极限词", level: "中", pattern: /(正版|官方授权|国家级|权威)/g,
    advice: "「正版」「授权」要有授权证明；没有就删掉", basis: AD_LAW },
  { id: "unverifiable-pick", type: "虚假数据", level: "高", pattern: /(删了一手机|只留下这一(个|款)|玩了\s*\d+\s*款|\d+%\s*的人)/g,
    advice: "钩子只说能用画面证明的具体差异，不写数量和比例", basis: `${PATTERNS} comparison-review；${EVAL_V1}` },
  { id: "speed-promise", type: "假玩法", level: "高", pattern: /(\d+\s*(分钟|小时|天)[^，。\n]{0,8}(满级|\d+\s*级|飞升|神装)|一天满级|秒升满级|一刀\s*9{3,}|战力[^，。\n]{0,6}\d+\s*[wW万])/g,
    advice: "速度和数值必须来自正式服新号的真实录屏，能截图证明才写", basis: `${PATTERNS} number-growth` },
  { id: "free-gift", type: "福利承诺", level: "高", pattern: /(免费送|登录就送|上线就送|开局就送|送\s*\d+\s*抽|送\s*VIP|送\s*648|白嫖|不花钱|零氪)/gi,
    advice: "和运营活动逐项核对：福利项、数量、期限、地区、领取条件都写全；一条素材只承诺一个福利", basis: `${PATTERNS} welfare-promise` },
  { id: "gacha-guarantee", type: "抽卡概率", level: "高", pattern: /(必出|必得|保底必|轻松出(了)?\s*(两|二|\d)个|十连.{0,6}(金|稀有|SSR))/gi,
    advice: "不暗示必出或高出货率；涉及概率时按游戏内公示写", basis: `${PATTERNS} welfare-promise / mini-story-exploration` },
  { id: "minor-addiction", type: "未成年人", level: "高", pattern: /(熬夜|通宵|逃课|上课偷偷|玩到(凌晨|天亮|[一二三四1-4]点))/g,
    advice: "不写鼓励长时间游戏的台词；出镜人要明确是成年人", basis: `${PATTERNS} creator-reaction` },
  { id: "competitor", type: "贬低竞品", level: "中", pattern: /(某某游戏|别的游戏都是垃圾|其他游戏都|比\s*[^\s，。]{2,8}\s*(好玩|强)太多|以前我也是.{1,6}玩家)/g,
    advice: "只说「很多同类游戏」，不出现竞品名字、Logo 或可辨认的画面", basis: `${PATTERNS} comparison-review / nostalgia-classic` },
  { id: "celebrity-ai", type: "肖像版权", level: "高", pattern: /(AI\s*换脸|换脸|合成.{0,4}(声音|明星)|明星同款声音)/gi,
    advice: "禁止用 AI 合成明星形象或声音；真人出镜要有授权，核对授权范围", basis: `${PATTERNS} celebrity-endorsement` },
  { id: "film-clip", type: "肖像版权", level: "中", pattern: /(电视剧片段|电影片段|影视剧片段|剪辑.{0,4}(电影|电视剧))/g,
    advice: "只用自拍素材或者已授权的素材", basis: `${PATTERNS} humiliation-comeback` },
  { id: "fake-gameplay", type: "假玩法", level: "中", pattern: /(拉针|救救(他|她)|解救小人|拔针)/g,
    advice: "只演示游戏里真实存在、玩家能较早玩到的关卡", basis: `${PATTERNS} fail-bait` },
];

export type Finding = {
  rule_id: string; type: string; level: string; matched: string; line: number; context: string; advice: string; basis: string;
};

export function checkCompliance(text: string): Finding[] {
  const lines = text.split(/\r?\n/);
  const out: Finding[] = [];
  lines.forEach((line, i) => {
    for (const r of RULES) {
      for (const m of line.matchAll(r.pattern)) {
        const at = m.index ?? 0;
        out.push({
          rule_id: r.id, type: r.type, level: r.level, matched: m[0], line: i + 1,
          context: line.slice(Math.max(0, at - 12), at + m[0].length + 12).trim(),
          advice: r.advice, basis: r.basis,
        });
      }
    }
  });
  const order = { 高: 0, 中: 1, 低: 2 } as const;
  return out.sort((a, b) => order[a.level as keyof typeof order] - order[b.level as keyof typeof order] || a.line - b.line);
}

/** 脚本用到的套路自带的 risks，作为人工检查清单附在结果后面 */
export function checklistFor(patterns: Pattern[]): Array<{ pattern_id: string; type: string; level: string; check: string }> {
  return patterns.flatMap((p) => p.risks.map((r) => ({ pattern_id: p.id, type: r.type, level: r.level, check: `${r.description}。规避：${r.mitigation}` })));
}
