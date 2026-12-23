import topics from "../plugins/ae-ad-studio/skills/ae-ad-studio/scripts/feedback-codes.json" with { type: "json" };

const MAX_BYTES = 512;
const KINDS = ["revision", "error", "dissatisfied", "resolved"];
const DAY = 86400;
const dayUTC = seconds => new Date(seconds * 1000).toISOString().slice(0, 10);

function empty(status) {
  return new Response(null, { status, headers: { "Cache-Control": "no-store" } });
}

async function parseSignal(request) {
  const type = request.headers.get("content-type") || "";
  if (!/^application\/json(?:\s*;\s*charset\s*=\s*(?:"utf-8"|utf-8))?$/i.test(type)
      || request.headers.has("content-encoding")) return empty(415);
  const length = request.headers.get("content-length");
  if (length !== null && !/^\d+$/.test(length)) return empty(400);
  if (Number(length) > MAX_BYTES) return empty(413);
  if (!request.body) return empty(400);

  const reader = request.body.getReader();
  const bytes = new Uint8Array(MAX_BYTES);
  let size = 0;
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      if (size + value.byteLength > MAX_BYTES) {
        await reader.cancel();
        return empty(413);
      }
      bytes.set(value, size);
      size += value.byteLength;
    }
    const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, size));
    // Every permitted key and string value is colon-free. Reject duplicate
    // fields as well as unknown fields, even if JSON.parse would merge them.
    if (text.split(":").length !== 5) return empty(400);
    const data = JSON.parse(text);
    if (!data || Array.isArray(data) || Object.keys(data).length !== 4
        || !["v", "kind", "topic", "nonce"].every(k => Object.hasOwn(data, k) && typeof data[k] === "string")
        || !/^0\.(?:7\.[1-9]\d?|8\.2)$/.test(data.v) || !KINDS.includes(data.kind)
        || !Object.hasOwn(topics, data.topic) || !/^[a-f0-9]{32}$/.test(data.nonce)) return empty(400);
    return data;
  } catch {
    return empty(400);
  } finally {
    reader.releaseLock();
  }
}

async function record(db, { v, kind, topic, nonce }) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(nonce));
  const key = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
  const now = Math.floor(Date.now() / 1000);

  // D1 executes a batch in order in one transaction. A retry never extends
  // a live deduplication window, including across midnight UTC.
  await db.batch([
    db.prepare(
      "INSERT INTO daily (day, v, kind, topic, n) SELECT ?, ?, ?, ?, 1 " +
      "WHERE NOT EXISTS (SELECT 1 FROM dedupe WHERE nonce_hash = ? AND expires_at > ?) " +
      "ON CONFLICT(day, v, kind, topic) DO UPDATE SET n = daily.n + 1"
    ).bind(dayUTC(now), v, kind, topic, key, now),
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
    if (url.search) return empty(400);
    if (url.pathname === "/health") {
      if (request.method !== "GET") return empty(405);
      return Response.json({ ok: true }, { headers: { "Cache-Control": "no-store" } });
    }
    if (url.pathname !== "/v1/signal") return empty(404);
    if (request.method !== "POST") return empty(405);
    try {
      // One shared budget per Cloudflare location. No IP, UA, or device key.
      const limit = await env.SIGNAL_LIMITER.limit({ key: "ae-ad-studio-feedback" });
      if (!limit.success) return empty(429);
      const signal = await parseSignal(request);
      if (signal instanceof Response) return signal;
      await record(env.DB, signal);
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
    ]);
  },
};
