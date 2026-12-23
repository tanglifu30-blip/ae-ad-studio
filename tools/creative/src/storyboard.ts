// 分镜：把 AI 写的脚本解析成结构化镜头表，按中文口播语速估算时长，并做几项确定性检查。
// 脚本格式与 eval 一致：| 镜号 | 时间 | 画面 | 口播/台词 | 字幕 |

export type Shot = {
  no: number; start: number; end: number; visual: string; voiceover: string; caption: string;
  voiceover_chars: number; voiceover_seconds: number;
};

export type StoryboardResult = {
  shots: Shot[];
  total_seconds: number;
  voiceover_chars: number;
  issues: string[];
};

/** 中文口播一般每秒 4 到 5 个字。按 4.5 字/秒估算，偏快的脚本会被提示 */
export const CHARS_PER_SECOND = 4.5;

const countChars = (s: string) => s.replace(/[（(][^）)]*[）)]/g, "").replace(/[\s，。！？、；：“”‘’"'…—\-|·,.!?;:]/g, "").length;

function parseTime(cell: string): [number, number] | null {
  const m = cell.match(/^(\d+(?:\.\d+)?)(?:\s*[s秒])?\s*[-~–—至到]\s*(\d+(?:\.\d+)?)(?:\s*[s秒])?$/i);
  if (!m) return null;
  const start = Number(m[1]), end = Number(m[2]);
  return Number.isFinite(start) && Number.isFinite(end) ? [start, end] : null;
}

// Only an odd run of backslashes escapes a pipe. Keep all other backslashes.
function tableCells(line: string): string[] {
  const cells: string[] = [];
  let cell = "", escaped = false;
  for (const ch of line.slice(1)) {
    if (ch === "|") {
      if (escaped) cell = cell.slice(0, -1) + "|";
      else {
        cells.push(cell.trim());
        cell = "";
      }
    } else {
      cell += ch;
    }
    escaped = ch === "\\" && !escaped;
  }
  if (cell) cells.push(cell.trim());
  return cells;
}

export function parseStoryboard(text: string, issues: string[] = []): Shot[] {
  const shots: Shot[] = [];
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line.startsWith("|")) continue;
    const cells = tableCells(line);
    if (cells.length < 5 || !/^\d+$/.test(cells[0] ?? "")) continue;   // 跳过表头和分隔行
    const t = parseTime(cells[1] ?? "");
    if (!t) {
      issues.push(`第 ${cells[0]} 镜时间格式无效，已跳过。请用非负秒数，例如 1s-3s`);
      continue;
    }
    const voiceover = (cells[3] ?? "").replace(/^[—\-–]+$/, "");
    const chars = countChars(voiceover);
    shots.push({
      no: Number(cells[0]), start: t[0], end: t[1], visual: cells[2] ?? "", voiceover,
      caption: (cells[4] ?? "").replace(/^[—\-–]+$/, ""), voiceover_chars: chars,
      voiceover_seconds: Math.round((chars / CHARS_PER_SECOND) * 10) / 10,
    });
  }
  return shots;
}

export function buildStoryboard(text: string, targetSeconds?: number): StoryboardResult {
  const issues: string[] = [];
  const shots = parseStoryboard(text, issues);
  if (!shots.length) {
    return { shots, total_seconds: 0, voiceover_chars: 0, issues: [...issues, "没有解析到镜头。请用表格格式：| 镜号 | 时间 | 画面 | 口播/台词 | 字幕 |，时间写成 0-3s"] };
  }
  shots.forEach((s, i) => {
    const prev = shots[i - 1];
    if (i === 0 && s.start !== 0) issues.push(`第 1 镜从 ${s.start}s 开始，应该从 0s 开始`);
    if (prev && s.start !== prev.end) issues.push(`第 ${s.no} 镜从 ${s.start}s 开始，和上一镜的结束时间 ${prev.end}s 不衔接`);
    const len = s.end - s.start;
    if (len <= 0) issues.push(`第 ${s.no} 镜的时长不对（${s.start}-${s.end}s）`);
    // Decimal timestamps can subtract to just below the boundary (4.6 - 3.1).
    // 1e-12 s covers rounding within 3600 s, well below the 1e-8 s shot precision.
    else if (s.voiceover_seconds > len + 0.5 + 1e-12) issues.push(`第 ${s.no} 镜口播 ${s.voiceover_chars} 字，约需 ${s.voiceover_seconds}s，但镜头只有 ${len}s，念不完`);
  });
  const first = shots[0]!;
  if (first.end > 3.5) issues.push(`第 1 镜长 ${first.end - first.start}s。钩子最好在前 3 秒内完成，可以把第 1 镜拆短`);
  if (!first.caption) issues.push("第 1 镜没有字幕。信息流常常静音播放，开场要靠画面和字幕独立成立");
  const silentGap = shots.filter((s) => s.voiceover && !s.caption).map((s) => s.no);
  if (silentGap.length) issues.push(`第 ${silentGap.join("、")} 镜有口播但没有字幕，静音时看不懂`);
  const last = shots.at(-1)!;
  if (!/(游戏|实机|录屏|界面|关卡|开局|下载|试玩|Playable)/i.test(last.visual)) {
    issues.push("最后一镜没有出现真实游戏画面或下载引导。结尾要交给真实玩法（承接层），不能只停在剧情上");
  }
  const total = last.end;
  if (targetSeconds && Math.abs(total - targetSeconds) > Math.max(3, targetSeconds * 0.15)) {
    issues.push(`总时长 ${total}s，和要求的 ${targetSeconds}s 差得较多`);
  }
  return { shots, total_seconds: total, voiceover_chars: shots.reduce((n, s) => n + s.voiceover_chars, 0), issues };
}
