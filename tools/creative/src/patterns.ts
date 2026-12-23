// 套路库：读取 knowledge/dist/patterns.bundle.json，按品类、关键词筛选。
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";

export type Pattern = {
  id: string; name: string; category: string; genres: string[]; audience?: string;
  core_motivation: string[];
  hook: { window_seconds: number; visual: string; voiceover: string; caption: string; templates: string[] };
  flow: Record<"hook" | "conflict" | "decision" | "feedback" | "reward" | "escalation" | "conversion", string>;
  structure: Array<{ phase: string; start: number; end: number; content: string }>;
  duration_seconds: { min: number; max: number };
  production: { forms: string[]; cost: string; notes?: string };
  variation_knobs: string[];
  risks: Array<{ type: string; level: string; description: string; mitigation: string }>;
  fatigue_notes?: string;
  examples: Array<{ summary: string; source: string }>;
  provenance: { status: string; basis: string; sources?: string[]; updated?: string };
};

export class PatternLibrary {
  readonly patterns: Pattern[];
  /** 版本号：bundle 的修改日期加内容哈希前 8 位，存进每条脚本，方便按版本比较效果 */
  readonly version: string;

  constructor(bundlePath: string, entries?:Pattern[]) {
    const text = entries ? JSON.stringify(entries, null, 2)+"\n" : readFileSync(bundlePath, "utf8");
    this.patterns = JSON.parse(text) as Pattern[];
    // 版本只由内容决定：最近一次更新日期 + 内容哈希。同一份 bundle 在哪台机器上都是同一个版本号
    const day = this.patterns.map((p) => p.provenance.updated ?? "").sort().at(-1) || "unknown";
    this.version = `${day}.${createHash("sha256").update(text).digest("hex").slice(0, 8)}`;
  }

  get genres(): string[] {
    return [...new Set(this.patterns.flatMap((p) => p.genres))].sort();
  }

  byId(id: string): Pattern | undefined {
    return this.patterns.find((p) => p.id === id);
  }

  /** 品类精确匹配，再把「通用」套路排在后面；关键词在名称、钩子、七层心流、案例里查 */
  search(opts: { genre?: string; keyword?: string; ids?: string[]; limit: number }): Pattern[] {
    let list = this.patterns;
    if (opts.ids?.length) list = list.filter((p) => opts.ids!.includes(p.id));
    if (opts.genre) {
      const g = opts.genre;
      list = list.filter((p) => p.genres.includes(g) || p.genres.includes("通用"));
      list = [...list].sort((a, b) => Number(b.genres.includes(g)) - Number(a.genres.includes(g)));
    }
    if (opts.keyword) {
      const k = opts.keyword.toLowerCase();
      list = list.filter((p) =>
        [p.id, p.name, p.category, ...p.genres, p.hook.visual,p.hook.caption,p.hook.voiceover, ...p.core_motivation, ...p.hook.templates, ...Object.values(p.flow), ...p.examples.map((e) => e.summary)]
          .join(" ").toLowerCase().includes(k));
    }
    return list.slice(0, opts.limit);
  }

  /** 给 AI 看的精简版：去掉 provenance 和来源链接，案例只留摘要 */
  static brief(p: Pattern): Record<string, unknown> {
    return {
      id: p.id, status: p.provenance.status, name: p.name, category: p.category, genres: p.genres, audience: p.audience,
      core_motivation: p.core_motivation, hook: p.hook, flow: p.flow, structure: p.structure,
      duration_seconds: p.duration_seconds, production: p.production, variation_knobs: p.variation_knobs,
      risks: p.risks, fatigue_notes: p.fatigue_notes,
      examples: p.examples.map((e) => e.summary + (e.source === "虚构示例" ? "（虚构示例）" : "")),
    };
  }
}
