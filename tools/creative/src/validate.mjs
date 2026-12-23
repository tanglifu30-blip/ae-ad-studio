// Adapted from the local creative library validator. No source scripts run at runtime.
import {basename} from 'node:path';
import schema from './pattern.schema.json';
export function validate(p,file) {
  const errors=[];
  check(p,schema,'$',errors);
  if(!errors.length) crossCheck(p,file,errors);
  if(errors.length) throw Error('invalid pattern');
}

function check(value, s, path, errors) {
  const t = Array.isArray(value) ? "array" : value === null ? "null" : typeof value;
  if (s.type) {
    const ok = s.type === "integer" ? Number.isInteger(value) : s.type === t;
    if (!ok) return errors.push(`${path}: 应为 ${s.type}，实际是 ${t}`);
  }
  if (s.enum && !s.enum.includes(value)) errors.push(`${path}: "${value}" 不在可选值 [${s.enum.join(", ")}] 内`);
  if (s.pattern && typeof value === "string" && !new RegExp(s.pattern).test(value)) errors.push(`${path}: "${value}" 不符合格式 ${s.pattern}`);
  if (s.minLength != null && typeof value === "string" && value.length < s.minLength) errors.push(`${path}: 长度不足 ${s.minLength}`);
  if (s.minimum != null && typeof value === "number" && value < s.minimum) errors.push(`${path}: ${value} 小于最小值 ${s.minimum}`);
  if (s.maximum != null && typeof value === "number" && value > s.maximum) errors.push(`${path}: ${value} 大于最大值 ${s.maximum}`);
  if (t === "array") {
    if (s.minItems != null && value.length < s.minItems) errors.push(`${path}: 至少需要 ${s.minItems} 项`);
    if (s.items) value.forEach((v, i) => check(v, s.items, `${path}[${i}]`, errors));
  }
  if (t === "object") {
    for (const k of s.required ?? []) if (!(k in value)) errors.push(`${path}: 缺少字段 ${k}`);
    for (const [k, v] of Object.entries(value)) {
      if (Object.hasOwn(s.properties ?? {}, k)) check(v, s.properties[k], `${path}.${k}`, errors);
      else if (s.additionalProperties === false) errors.push(`${path}: 多余字段 ${k}`);
    }
  }
}

// schema 表达不了的规则
function crossCheck(p, file, errors) {
  if (p.id !== basename(file, ".json")) errors.push(`id "${p.id}" 与文件名不一致`);
  const st = p.structure ?? [];
  st.forEach((seg, i) => {
    if (seg.end <= seg.start) errors.push(`structure[${i}] 结束时间要大于开始时间`);
    if (i === 0 && seg.start !== 0) errors.push(`structure[0] 要从 0 秒开始`);
    if (i > 0 && seg.start !== st[i - 1].end) errors.push(`structure[${i}] 开始时间 ${seg.start} 与上一段结束时间 ${st[i - 1].end} 不衔接`);
  });
  const d = p.duration_seconds;
  if (d && d.min > d.max) errors.push(`duration_seconds.min 大于 max`);
  const total = st.at(-1)?.end;
  if (d && total != null && (total < d.min || total > d.max)) errors.push(`structure 总时长 ${total}s 不在 duration_seconds ${d.min}-${d.max}s 范围内`);
  if (p.hook && st[0] && p.hook.window_seconds > st[0].end) errors.push(`hook.window_seconds 超过了第一段的时长`);
  for (const [i, ex] of (p.examples ?? []).entries()) {
    if (ex.source !== "虚构示例" && !/^https?:\/\//.test(ex.source)) errors.push(`examples[${i}].source 要写链接或“虚构示例”`);
  }
  if (p.provenance?.basis === "公开案例拆解" && !(p.provenance.sources?.length)) errors.push(`basis 为“公开案例拆解”时 provenance.sources 不能为空`);
}

