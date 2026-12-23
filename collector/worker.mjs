import topics from "../plugins/ae-ad-studio/skills/ae-ad-studio/scripts/feedback-codes.json" with { type: "json" };

import library from "../plugins/ae-ad-studio/skills/ae-ad-studio/scripts/case-catalog.json" with { type: "json" };

import guard from "../plugins/ae-ad-studio/skills/ae-ad-studio/scripts/summary-guard.json" with { type: "json" };

const OPEN = "/v3/lesson";
const CREATIVE = "/v3/creative";
const unsuitable = new RegExp(guard.creative.exclude, "i");
const rejectCharacter = new RegExp(guard.unsafe_character);
const deny = guard.deny.map(pattern => new RegExp(pattern, "i"));
const unverified = new RegExp(guard.unverified, "i");
const compactDeny = guard.compact_deny.map(pattern => new RegExp(pattern, "i"));

function validatedSummary(input, creative) {
  const rules = creative ? guard.creative : guard;
  const summary = {};
  const parts = [];
  for (const [field, [min, max]] of Object.entries(rules.bounds)) {
    const values = field === "solution" ? input[field] : [input[field]];
    if (!Array.isArray(values) || !values.length || values.length > rules.max_steps) return null;
    for (const text of values) {
      if (typeof text !== "string" || text.length < min || text.length > max ||
          text.trim() !== text || text.normalize("NFC") !== text || rejectCharacter.test(text) ||
          (text.match(/[a-zA-Z\u3400-\u9fff]/g) || []).length < 3 ||
          deny.some(rule => rule.test(text))) return null;
      parts.push(text);
    }
    summary[field] = input[field];
  }
  if (unverified.test(summary.verification)) return null;
  const all = parts.join("");
  const compact = all.replace(/[^a-zA-Z0-9\u3400-\u9fff]/g, "");
  if (all.length > guard.max_chars || new Set(parts).size !== parts.length ||
      compactDeny.some(rule => rule.test(compact))) return null;
  if (creative) {
    const normalized = parts.map(s => s.toLowerCase().replace(/[^a-z0-9\u3400-\u9fff]/g, ""));
    if (unsuitable.test(compact) || unsuitable.test(all) || unverified.test(compact) ||
        new Set(normalized).size !== normalized.length) return null;
  }
  return summary;
}

const MAX_BYTES = 512;
const endpoints = new Map([
  [CREATIVE, ["v", "nonce", "policy", "confirmed", "consent", ...Object.keys(guard.creative.bounds)]],
  [OPEN, ["v", "nonce", "policy", "confirmed", "consent", ...Object.keys(guard.bounds)]],
  ["/v1/signal", ["v", "kind", "topic", "nonce"]],
  ["/v2/diagnostic", ["v", "policy", "kind", "issue", "context", "impact", "nonce"]],
  ["/v2/lesson", ["v", "policy", "confirmed", "consent", "issue", "context", "steps", "proof", "nonce"]],
]);
const currentVersion = /^0\.(?:9|10|11)\.(?:0|[1-9]\d?)$/;
const KINDS = ["revision", "error", "dissatisfied", "resolved"];
const DAY = 86400;
const dayUTC = seconds => new Date(seconds * 1000).toISOString().slice(0, 10);

function empty(status) {
  return new Response(null, { status, headers: { "Cache-Control": "no-store" } });
}

async function parseSignal(request, path) {
  const bound = path === OPEN || path === CREATIVE ? guard.max_bytes : MAX_BYTES;
  const type = request.headers.get("content-type") || "";
  if (!/^application\/json(?:\s*;\s*charset\s*=\s*(?:"utf-8"|utf-8))?$/i.test(type)
      || request.headers.has("content-encoding")) return empty(415);
  const length = request.headers.get("content-length");
  if (length !== null && !/^\d+$/.test(length)) return empty(400);
  if (Number(length) > bound) return empty(413);
  if (!request.body) return empty(400);

  const reader = request.body.getReader();
  const bytes = new Uint8Array(bound);
  let size = 0;
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      if (size + value.byteLength > bound) {
        await reader.cancel();
        return empty(413);
      }
      bytes.set(value, size);
      size += value.byteLength;
    }
    const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, size));
    // Every permitted key and string value is colon-free. Reject duplicate
    // fields as well as unknown fields, even if JSON.parse would merge them.
    const fields = endpoints.get(path);
    if (text.includes("\\") || text.split(":").length !== fields.length + 1) return empty(400);
    const data = JSON.parse(text);
    if (!data || Array.isArray(data) || Object.keys(data).length !== fields.length ||
        !fields.every(k => Object.hasOwn(data, k) &&
          (k === "steps" || k === "solution" || k === "confirmed" || typeof data[k] === "string")) ||
        !/^[a-f0-9]{32}$/.test(data.nonce)) return empty(400);
    if (path === OPEN || path === CREATIVE) {
      const creative = path === CREATIVE;
      const rules = creative ? guard.creative : guard;
      const version = creative ? /^0\.11\.(?:0|[1-9]\d?)$/ : /^0\.(?:10|11)\.(?:0|[1-9]\d?)$/;
      if (!version.test(data.v) || data.policy !== rules.policy ||
          data.consent !== rules.consent || data.confirmed !== true) return empty(400);
      const summary = validatedSummary(data, creative);
      if (!summary) return empty(400);
      // Store only the fixed generalized fields for this route. No client-provided owner, label or decision.
      return { v: data.v, nonce: data.nonce, summary: JSON.stringify(summary) };
    }
    if (path === "/v1/signal") {
      if (!(/^0\.(?:7\.[1-9]\d?|8\.2)$/.test(data.v) || currentVersion.test(data.v)) ||
          !KINDS.includes(data.kind) || !Object.hasOwn(topics, data.topic)) return empty(400);
      return data;
    }

    if (!currentVersion.test(data.v) || !Object.hasOwn(library.issues, data.issue)) return empty(400);
    const issue = library.issues[data.issue];
    if (!issue.contexts.includes(data.context)) return empty(400);
    // The receiver owns routing. A client can never choose a file or override a role.
    if (path === "/v2/diagnostic") {
      if (data.policy !== "diagnostics-v1" || !KINDS.includes(data.kind) ||
          !Object.hasOwn(library.impacts, data.impact)) return empty(400);
    } else {
      if (data.policy !== "lesson-v1" || data.confirmed !== true || data.consent !== "once" ||
          !issue.proofs.includes(data.proof) || !Array.isArray(data.steps) ||
          data.steps.length < 1 || data.steps.length > 4 ||
          data.steps.some(s => typeof s !== "string" || !issue.steps.includes(s)) ||
          new Set(data.steps).size !== data.steps.length) return empty(400);
    }
    return { ...data, role: issue.role, topic: issue.topic };
  } catch {
    return empty(400);
  } finally {
    reader.releaseLock();
  }
}

function aggregate(db, path, data, now, key) {
  const { v, kind, topic, role, issue, context, impact, proof, steps } = data;
  const day = dayUTC(now);
  const unseen = "WHERE NOT EXISTS (SELECT 1 FROM dedupe WHERE nonce_hash = ? AND expires_at > ?) ";
  if (path === OPEN || path === CREATIVE) {
    return db.prepare("INSERT INTO open_lesson(day,v,summary) SELECT ?,?,? " + unseen +
      "ON CONFLICT DO NOTHING").bind(day, v, data.summary, key, now);
  }
  if (path === "/v2/diagnostic") {
    return db.prepare(
      "INSERT INTO diagnostic_daily (day,v,kind,role,topic,issue,context,impact,n) " +
      "SELECT ?,?,?,?,?,?,?,?,1 " + unseen + "ON CONFLICT DO UPDATE SET n=diagnostic_daily.n+1"
    ).bind(day, v, kind, role, topic, issue, context, impact, key, now);
  }
  if (path === "/v2/lesson") {
    return db.prepare(
      "INSERT INTO lesson_daily (day,v,role,topic,issue,context,steps,proof,n) " +
      "SELECT ?,?,?,?,?,?,?,?,1 " + unseen + "ON CONFLICT DO UPDATE SET n=lesson_daily.n+1"
    ).bind(day, v, role, topic, issue, context, steps.join("."), proof, key, now);
  }
  return db.prepare(
    "INSERT INTO daily (day, v, kind, topic, n) SELECT ?, ?, ?, ?, 1 " + unseen +
    "ON CONFLICT(day, v, kind, topic) DO UPDATE SET n = daily.n + 1"
  ).bind(day, v, kind, topic, key, now);
}

async function record(db, path, data) {
  const { nonce } = data;
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(nonce));
  const key = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
  const now = Math.floor(Date.now() / 1000);

  // D1 executes a batch in order in one transaction. A retry never extends
  // a live deduplication window, including across midnight UTC.
  await db.batch([
    aggregate(db, path, data, now, key),
    db.prepare(
      "INSERT INTO dedupe (nonce_hash, expires_at) VALUES (?, ?) " +
      "ON CONFLICT(nonce_hash) DO UPDATE SET expires_at = excluded.expires_at " +
      "WHERE dedupe.expires_at <= ?"
    ).bind(key, now + 2 * DAY, now),
  ]);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.protocol !== "https:" || url.search) return empty(400);
    if (url.pathname === "/health") {
      if (request.method !== "GET") return empty(405);
      return Response.json({ ok: true }, { headers: { "Cache-Control": "no-store" } });
    }
    if (!endpoints.has(url.pathname)) return empty(404);
    if (request.method !== "POST") return empty(405);
    try {
      // One shared budget per Cloudflare location. No IP, UA, or device key.
      const limit = await env.SIGNAL_LIMITER.limit({ key: "ae-ad-studio-feedback" });
      if (!limit.success) return empty(429);
      const signal = await parseSignal(request, url.pathname);
      if (signal instanceof Response) return signal;
      await record(env.DB, url.pathname, signal);
      return empty(204);
    } catch {
      return empty(503);
    }
  },

  async scheduled(_controller, env) {
    const now = Math.floor(Date.now() / 1000);
    await env.DB.batch([
      env.DB.prepare("DELETE FROM dedupe WHERE expires_at <= ?").bind(now),
      env.DB.prepare("DELETE FROM daily WHERE day < ?").bind(dayUTC(now - 89 * DAY)),
      env.DB.prepare("DELETE FROM diagnostic_daily WHERE day < ?").bind(dayUTC(now - 29 * DAY)),
      env.DB.prepare("DELETE FROM open_lesson WHERE day < ?").bind(dayUTC(now - (guard.retention_days - 1) * DAY)),
      env.DB.prepare("DELETE FROM lesson_daily WHERE day < ?").bind(dayUTC(now - 29 * DAY)),
    ]);
  },
};
