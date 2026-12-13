import { test } from "node:test";
import assert from "node:assert/strict";
import * as p from "../src/push.js";

const DB = "435afb00-565e-81d3-b9b9-c57250e55386";
const ENV = { NOTION_QUEUE_DB: DB.replace(/-/g, ""), NOTION_WEBHOOK_SECRET: "secret_abc", BUMP_TOKEN: "tok" };
const event = (over = {}) => ({
  type: "page.properties_updated",
  authors: [{ id: "person-1", type: "person" }],
  entity: { id: "page-1", type: "page" },
  data: { parent: { id: DB, type: "database" } },
  ...over,
});
const ctx = () => { const c = { waited: [] }; c.waitUntil = (pr) => c.waited.push(pr); return c; };
const deps = (self = "bot-1") => { const d = { bumps: 0 }; d.bump = async () => { d.bumps++; }; d.selfId = async () => self; return d; };

async function signed(body, secret = ENV.NOTION_WEBHOOK_SECRET) {
  const raw = JSON.stringify(body);
  return new Request("https://w.example/notion-webhook", {
    method: "POST", body: raw, headers: { "X-Notion-Signature": await p.notionSignature(secret, raw) },
  });
}

test("signature matches Notion's format", async () => {
  const sig = await p.notionSignature("k", "{}");
  assert.match(sig, /^sha256=[0-9a-f]{64}$/);
});

test("a signed queue event starts a run", async () => {
  const d = deps(); const c = ctx();
  const res = await p.handleNotionWebhook(await signed(event()), ENV, c, d);
  assert.equal(res.status, 202);
  await Promise.all(c.waited);
  assert.equal(d.bumps, 1);
});

test("a bad signature is refused", async () => {
  const d = deps();
  const res = await p.handleNotionWebhook(await signed(event(), "wrong"), ENV, ctx(), d);
  assert.equal(res.status, 401);
  assert.equal(d.bumps, 0);
});

test("handshake token is logged before the secret is set, then refused unsigned", async () => {
  const logs = [];
  const orig = console.log; console.log = (m) => logs.push(m);
  try {
    const req = new Request("https://w.example/notion-webhook", { method: "POST", body: JSON.stringify({ verification_token: "secret_new" }) });
    const res = await p.handleNotionWebhook(req, { NOTION_QUEUE_DB: DB }, ctx(), deps());
    assert.equal(res.status, 200);
  } finally { console.log = orig; }
  assert.match(logs[0], /secret_new/);
  const unsigned = new Request("https://w.example/notion-webhook", { method: "POST", body: JSON.stringify({ verification_token: "x" }) });
  assert.equal((await p.handleNotionWebhook(unsigned, ENV, ctx(), deps())).status, 401);
});

test("events outside the queue or from the Worker itself are ignored", async () => {
  assert.equal(p.isQueueEvent(ENV, event({ data: { parent: { id: "other", type: "database" } } }), "bot-1"), false);
  assert.equal(p.isQueueEvent(ENV, event({ type: "comment.created" }), "bot-1"), false);
  assert.equal(p.isQueueEvent(ENV, event({ authors: [{ id: "bot-1", type: "bot" }] }), "bot-1"), false);
  assert.equal(p.isQueueEvent(ENV, event({ authors: [{ id: "instinct-bot", type: "bot" }] }), "bot-1"), true);
  assert.equal(p.isQueueEvent(ENV, event({ type: "page.created" }), ""), true);
});

test("events matched by data source id work too", () => {
  const env = { NOTION_QUEUE_DB: "db", NOTION_QUEUE_SOURCE: "ds-1" };
  assert.equal(p.isQueueEvent(env, event({ data: { parent: { id: "x", type: "database", data_source_id: "ds-1" } } })), true);
});

test("/bump needs the bearer token", async () => {
  const d = deps();
  const mk = (auth) => new Request("https://w.example/bump", { method: "POST", headers: auth ? { Authorization: auth } : {} });
  assert.equal((await p.handleBump(mk("Bearer nope"), ENV, ctx(), d)).status, 401);
  assert.equal((await p.handleBump(mk("Bearer tok"), {}, ctx(), d)).status, 404);
  const c = ctx();
  assert.equal((await p.handleBump(mk("Bearer tok"), ENV, c, d)).status, 202);
  await Promise.all(c.waited);
  assert.equal(d.bumps, 1);
});

test("a burst of bumps becomes one run, plus one for events during it", async () => {
  let runs = 0;
  const b = new p.Bumper(async () => { runs++; await new Promise((r) => setTimeout(r, 20)); }, 10);
  const first = [b.bump(), b.bump(), b.bump()];
  await new Promise((r) => setTimeout(r, 15));
  const during = b.bump();
  await Promise.all([...first, during]);
  assert.equal(runs, 2);
  await b.bump();
  assert.equal(runs, 3);
});
