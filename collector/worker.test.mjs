import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import test from "node:test";
import topics from "../plugins/ae-ad-studio/skills/ae-ad-studio/scripts/feedback-codes.json" with { type: "json" };
import worker from "./worker.mjs";

const schema = readFileSync(new URL("./schema.sql", import.meta.url), "utf8");
const config = JSON.parse(readFileSync(new URL("./wrangler.jsonc", import.meta.url), "utf8"));
const sample = { v: "0.7.1", kind: "revision", topic: "opening", nonce: "ab".repeat(16) };
const base = "https://collector.invalid";
const day = 86_400_000;
const epoch = Date.UTC(2026, 8, 20, 12);

function setup(t) {
  t.mock.timers.enable({ apis: ["Date"], now: epoch });
  const sql = new DatabaseSync(":memory:");
  t.after(() => sql.close());
  sql.exec(schema);
  const keys = [];
  // Emulate D1's transactional batch with real SQLite, without a network service.
  const env = {
    DB: {
      prepare(query) {
        const stmt = sql.prepare(query);
        return { bind: (...args) => () => stmt.run(...args) };
      },
      async batch(jobs) {
        sql.exec("BEGIN");
        try {
          const results = jobs.map(run => run());
          sql.exec("COMMIT");
          return results;
        } catch (error) {
          sql.exec("ROLLBACK");
          throw error;
        }
      },
    },
    SIGNAL_LIMITER: {
      async limit({ key }) {
        keys.push(key);
        return { success: true };
      },
    },
  };
  const send = (data = sample, headers = {}) => {
    const body = typeof data === "string" || data instanceof Uint8Array || data instanceof ReadableStream
      ? data : JSON.stringify(data);
    return worker.fetch(new Request(base + "/v1/signal", {
      method: "POST", headers: { "Content-Type": "application/json", ...headers }, body, duplex: "half",
    }), env);
  };
  const rows = query => sql.prepare(query).all().map(row => ({ ...row }));
  return { sql, env, send, rows, keys };
}

test("only the liveness response is readable", async t => {
  const { env } = setup(t);
  const health = await worker.fetch(new Request(base + "/health"), env);
  assert.equal(health.status, 200);
  assert.deepEqual(await health.json(), { ok: true });
  for (const [method, path, status] of [
    ["GET", "/stats", 404], ["GET", "/daily", 404], ["GET", "/v1/signal", 405],
    ["POST", "/health", 405], ["POST", "/v1/signal?extra=value", 400],
    ["PUT", "/v1/signal", 405], ["OPTIONS", "/v1/signal", 405],
  ]) {
    const response = await worker.fetch(new Request(base + path, { method }), env);
    assert.equal(response.status, status);
    assert.equal(await response.text(), "");
  }
});

test("all known topics and kinds are counted one at a time within the patch range", async t => {
  const { send, rows } = setup(t);
  const kinds = ["revision", "error", "dissatisfied", "resolved"];
  for (const [i, topic] of Object.keys(topics).entries()) {
    const v = i % 2 ? "0.7.99" : "0.7.1";
    const nonce = i.toString(16).padStart(32, "0");
    assert.equal((await send({ v, topic, kind: kinds[i % 4], nonce })).status, 204);
  }
  assert.equal(rows("SELECT SUM(n) AS n FROM daily")[0].n, Object.keys(topics).length);
  assert.equal(rows("SELECT DISTINCT kind FROM daily").length, 4);
});

test("reject extra, missing, duplicate, non-string, unlisted and batched data", async t => {
  const { send, rows } = setup(t);
  const bad = [
    "malformed", null, [sample], { ...sample, n: 5 }, { ...sample, text: "note" },
    { ...sample, nonce: undefined }, { ...sample, nonce: "A".repeat(32) },
    { ...sample, nonce: "a".repeat(31) }, { ...sample, nonce: "a".repeat(33) },
    { ...sample, nonce: [sample.nonce] }, { ...sample, topic: "toString" },
    { ...sample, topic: "__proto__" }, { ...sample, topic: "not-a-topic" },
    { ...sample, kind: "comment" }, { ...sample, v: 0.71 },
    ...["0.7.0", "0.7.01", "0.7.100", "0.8.1", "0.7.1+extra"].map(v => ({ ...sample, v })),
    '{"v":"0.7.2",' + JSON.stringify(sample).slice(1), new Uint8Array([0xff, 0xff]),
  ];
  for (const body of bad) assert.equal((await send(body)).status, 400);
  assert.deepEqual(rows("SELECT * FROM daily"), []);
  assert.deepEqual(rows("SELECT * FROM dedupe"), []);
});

test("body limits hold for chunked requests and misleading sizes", async t => {
  const { send, rows } = setup(t);
  assert.equal((await send(sample, { "Content-Type": "text/plain" })).status, 415);
  assert.equal((await send(sample, { "Content-Encoding": "gzip" })).status, 415);
  assert.equal((await send(sample, { "Content-Length": "513" })).status, 413);
  const text = JSON.stringify(sample).padEnd(512);
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode(text));
      controller.enqueue(new Uint8Array([32]));
    },
  });
  assert.equal((await send(body, { "Content-Length": "100" })).status, 413);
  assert.deepEqual(rows("SELECT * FROM daily"), []);
  assert.equal((await send(text, { "Content-Type": "application/json; charset=utf-8" })).status, 204);
});

test("nonce replays never double count or extend expiry, including across UTC days", async t => {
  const { send, rows, keys } = setup(t);
  const headers = { "User-Agent": "test-agent", "CF-Connecting-IP": "192.0.2.1" };
  const responses = await Promise.all([send(sample, headers), send(), send()]);
  for (const r of responses) assert.equal(r.status, 204);
  assert.equal((await send({ ...sample, kind: "error" })).status, 204);
  assert.equal((await send({ ...sample, nonce: "cd".repeat(16) })).status, 204);
  t.mock.timers.tick(2 * day - 1000);
  assert.equal((await send()).status, 204);
  assert.deepEqual(rows("SELECT * FROM daily"), [
    { day: "2026-09-20", v: sample.v, kind: sample.kind, topic: sample.topic, n: 2 },
  ]);
  assert.deepEqual([...new Set(keys)], ["ae-ad-studio-feedback"]);
  const dedupe = rows("SELECT * FROM dedupe");
  assert.equal(dedupe.length, 2);
  for (const row of dedupe) {
    assert.deepEqual(Object.keys(row), ["nonce_hash", "expires_at"]);
    assert.match(row.nonce_hash, /^[a-f0-9]{64}$/);
    assert.equal(row.expires_at, (epoch + 2 * day) / 1000);
  }
  t.mock.timers.tick(1000);
  assert.equal((await send()).status, 204);
  assert.equal(rows("SELECT n FROM daily WHERE day = '2026-09-22'")[0].n, 1);
});

test("scheduled deletion keeps 90 UTC dates and at most 48 hours of active dedupe", async t => {
  const { env, send, rows } = setup(t);
  await send();
  t.mock.timers.tick(2 * day);
  await worker.scheduled({}, env);
  assert.deepEqual(rows("SELECT * FROM dedupe"), []);
  t.mock.timers.tick(87 * day);
  await worker.scheduled({}, env);
  assert.equal(rows("SELECT * FROM daily").length, 1);
  t.mock.timers.tick(day);
  await worker.scheduled({}, env);
  assert.deepEqual(rows("SELECT * FROM daily"), []);
});

test("rate limiting and unavailable bindings fail closed, with no partial writes", async t => {
  const { env, sql, send, rows } = setup(t);
  const limiter = env.SIGNAL_LIMITER;
  env.SIGNAL_LIMITER = { limit: async () => ({ success: false }) };
  assert.equal((await send()).status, 429);
  delete env.SIGNAL_LIMITER;
  assert.equal((await send()).status, 503);
  env.SIGNAL_LIMITER = limiter;
  sql.exec("CREATE TRIGGER fail BEFORE INSERT ON dedupe BEGIN SELECT RAISE(ABORT, 'db unavailable'); END");
  const error = await send();
  assert.equal(error.status, 503);
  assert.equal(await error.text(), "");
  assert.deepEqual(rows("SELECT * FROM daily"), []);
  assert.deepEqual(rows("SELECT * FROM dedupe"), []);
});

test("example configuration has rate limiting, expiry scheduling and no persisted Worker logs", () => {
  assert.equal(config.observability.enabled, false);
  assert.equal(config.observability.logs.enabled, false);
  assert.equal(config.observability.traces.enabled, false);
  assert.equal(config.d1_databases[0].binding, "DB");
  assert.equal(config.ratelimits[0].name, "SIGNAL_LIMITER");
  assert.deepEqual(config.ratelimits[0].simple, { limit: 12, period: 60 });
  assert.deepEqual(config.triggers.crons, ["*/5 * * * *"]);
});

test("retain previous counter protocol and count the current release", async t => {
  const {send,rows}=setup(t);
  const current=JSON.parse(readFileSync(new URL("../plugins/ae-ad-studio/plugin.json",import.meta.url))).version;
  for (const [i,v] of [...new Set(["0.7.5","0.8.2",current])].entries()) {
    const item={...sample,v,nonce:(i+1).toString(16).padStart(32,"0")};
    assert.equal((await send(item)).status,204);
    assert.equal((await send(item)).status,204);
    assert.equal(rows("SELECT n FROM daily WHERE v='"+v+"'")[0].n,1);
  }
});

const diag = { v: "0.9.0", kind: "error", issue: "cue", context: "dialogue", impact: "rework",
  policy: "diagnostics-v1", nonce: "ac".repeat(16) };
const lesson = { v: "0.9.0", issue: "cue", context: "dialogue", steps: ["clock", "caption"],
  proof: "waveform", confirmed: true, consent: "once", policy: "lesson-v1", nonce: "dc".repeat(16) };
const submit = (env, path, data, headers = {}) => worker.fetch(new Request(base + "/v2/" + path, {
  method: "POST", headers: { "Content-Type": "application/json", ...headers },
  body: typeof data === "string" ? data : JSON.stringify(data),
}), env);

test("diagnostics and lessons stay separate, derive ownership and never count twice", async t => {
  const {env, rows} = setup(t);
  for (const [name, body] of [["diagnostic", diag], ["lesson", lesson]]) {
    for (let i=0; i<2; i++) assert.equal((await submit(env, name, body)).status, 204);
    assert.equal((await worker.fetch(new Request(base+"/v2/"+name),env)).status,405);
    assert.equal((await submit(env, name+"?extra=value", body)).status,400);
  }
  assert.deepEqual(rows("SELECT * FROM daily"), []);
  assert.deepEqual(rows("SELECT * FROM diagnostic_daily"), [{
    day: "2026-09-20", v: "0.9.0", kind: "error", role: "ae-production", topic: "text_timing",
    issue: "cue", context: "dialogue", impact: "rework", n: 1,
  }]);
  assert.deepEqual(rows("SELECT * FROM lesson_daily"), [{
    day: "2026-09-20", v: "0.9.0", role: "ae-production", topic: "text_timing",
    issue: "cue", context: "dialogue", steps: "clock.caption", proof: "waveform", n: 1,
  }]);
  const other = {...lesson, nonce:"dd".repeat(16)};
  assert.equal((await submit(env, "lesson", other)).status,204);
  assert.deepEqual(rows("SELECT n FROM lesson_daily"),[{n:2}]);
  assert.equal(rows("SELECT * FROM dedupe").length,3);
});

test("require the exact consent, resolution and codes and reject all unbounded content", async t => {
  const {env,rows} = setup(t);
  for (const patch of [
    {confirmed:false},{confirmed:1},{confirmed:null},{consent:"always"},{consent:undefined},
    {role:"ae-review"},{topic:"other"},{details:"raw text"},{proof:"levels"},{proof:"__proto__"},
    {issue:"__proto__"},{v:"0.8.2"},{v:"0.9.00"},{policy:"diagnostics-v1"},{context:"opening"},
    {steps:[]},{steps:["caption","caption"]},{steps:"caption"},{steps:["clock",{}]},
    {steps:["clock","gain"]},{steps:["caption","clock","boundaries","compare","duck"]},
    {steps:["raw input"]},{steps:[["caption"]]},{nonce:"x".repeat(32)},
  ]) {
    assert.equal((await submit(env,"lesson",{...lesson,...patch})).status,400,JSON.stringify(patch));
  }
  for (const patch of [{v:"0.7.5"},{role:"ae-review"},{impact:"toString"},{impact:"major"},{policy:"lesson-v1"},
                        {message:"free"},{kind:"bad"},{issue:"not_in_catalog"},{context:"../"}]) {
    assert.equal((await submit(env,"diagnostic",{...diag,...patch})).status,400);
  }
  assert.equal((await submit(env,"lesson",JSON.stringify(lesson).replace("{",'{"confirmed":false,'))).status,400);
  assert.equal((await submit(env,"lesson",JSON.stringify(lesson).replace("cue","\\u0063ue"))).status,400);
  assert.equal((await submit(env,"lesson",JSON.stringify(lesson)+" ".repeat(513))).status,413);
  assert.equal((await submit(env,"lesson",lesson,{"Content-Encoding":"gzip"})).status,415);
  for (const name of ["lesson_daily","diagnostic_daily","daily","dedupe"]) {
    assert.deepEqual(rows("SELECT * FROM "+name),[]);
  }
});

test("catalog covers all roles and all topics with valid combinations", async t => {
  const {env,rows}=setup(t);
  const catalog=JSON.parse(readFileSync(new URL(
    "../plugins/ae-ad-studio/skills/ae-ad-studio/scripts/case-catalog.json",import.meta.url)));
  let index=0;
  for(const [issue,item] of Object.entries(catalog.issues)) {
    const body={...lesson,issue,context:item.contexts[0],steps:item.steps.slice(0,4),
      proof:item.proofs[0],nonce:(++index).toString(16).padStart(32,"0")};
    assert.equal((await submit(env,"lesson",body)).status,204,issue);
    const out=rows("SELECT issue,topic,role FROM lesson_daily").find(x=>x.issue===issue);
    assert.equal(out.role,item.role);
    assert.equal(out.topic,item.topic);
  }
  assert.deepEqual(rows("SELECT COUNT(DISTINCT role) roles, COUNT(DISTINCT topic) topics FROM lesson_daily"),
    [{roles:4,topics:Object.keys(topics).length}]);
});

test("30 days for detailed aggregates, 90 for counters, 48 hours for replay hashes", async t => {
  const {env,send,rows}=setup(t);
  await send();
  await submit(env,"lesson",lesson);
  await submit(env,"diagnostic",diag);
  t.mock.timers.tick(29*day);
  await worker.scheduled({},env);
  assert.equal(rows("SELECT * FROM dedupe").length,0);
  for (const table of ["daily","lesson_daily","diagnostic_daily"]) assert.equal(rows("SELECT * FROM "+table).length,1);
  t.mock.timers.tick(day);
  await worker.scheduled({},env);
  assert.equal(rows("SELECT * FROM daily").length,1);
  for (const table of ["lesson_daily","diagnostic_daily"]) assert.equal(rows("SELECT * FROM "+table).length,0);
});

test("new tables are additive, transaction failures and rate limits leave no partial submission", async t => {
  const {env,send,sql,rows}=setup(t);
  await send();
  sql.exec(schema);
  assert.deepEqual(rows("SELECT n FROM daily"),[{n:1}]);
  sql.exec("CREATE TRIGGER fail_lesson BEFORE INSERT ON dedupe BEGIN SELECT RAISE(ABORT,'reject'); END");
  assert.equal((await submit(env,"lesson",lesson)).status,503);
  assert.deepEqual(rows("SELECT * FROM lesson_daily"),[]);
  env.SIGNAL_LIMITER.limit=async()=>({success:false});
  assert.equal((await submit(env,"diagnostic",diag)).status,429);
  assert.deepEqual(rows("SELECT * FROM diagnostic_daily"),[]);
  assert.equal((await worker.fetch(new Request("http://collector.invalid/v2/lesson"),env)).status,400);
});
