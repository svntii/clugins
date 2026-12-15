import { test } from "node:test";
import assert from "node:assert/strict";
import * as d from "../src/dispatch.js";

const card = (over = {}) => ({
  page_id: "p1", id: "AQ-1", title: "Summarise the lease PDF", lane: "auto", status: "submitted",
  inputs: "lease.pdf", done_when: "Five bullet summary", limits: "", result: "", result_link: "",
  check: "", handled_by: "", due: "", ...over,
});

const routeAnswers = ({ lane = "local", p = 0.9, fits = 0.9, outward = 0.05, effort = "0", conf = 0.9 } = {}) => ({
  lane: { choice: lane, probabilities: { [lane]: p }, confidence: p },
  any_lane_fits: { noul: fits },
  outward: { noul: outward },
  effort: { score: effort, confidence: conf },
});

const checkAnswers = (over = {}) => {
  const out = Object.fromEntries(Object.keys(d.CHECKS).map((k) => [k, { noul: 0.05 }]));
  for (const [k, v] of Object.entries(over)) out[k] = { noul: v };
  return out;
};

class FakeQueue {
  constructor(byStatus = {}) { this.byStatus = byStatus; this.updates = []; }
  async cards(status) { return this.byStatus[status] || []; }
  async update(id, f) { this.updates.push([id, f]); }
}

const KEY = { TYPESAFE_API_KEY: "test" };

test("claude is listed first", () => assert.equal(Object.keys(d.LANES)[0], "claude"));

test("no Jev goes to claude", async () => {
  const [lane, note] = await d.route({}, card());
  assert.equal(lane, "claude");
  assert.match(note, /not set up/);
});

test("confident route keeps the lane", async () => {
  const [lane] = await d.route(KEY, card(), async () => routeAnswers({ lane: "code" }));
  assert.equal(lane, "code");
});

for (const [name, over] of [["outward", { outward: 0.6 }], ["low p", { p: 0.5 }], ["low fit", { fits: 0.5 }], ["hard", { effort: "2", conf: 0.8 }]]) {
  test(`${name} goes to claude`, async () => {
    const [lane] = await d.route(KEY, card(), async () => routeAnswers(over));
    assert.equal(lane, "claude");
  });
}

test("Jev error goes to claude", async () => {
  const [lane, note] = await d.route(KEY, card(), async () => { throw new Error("down"); });
  assert.equal(lane, "claude");
  assert.match(note, /down/);
});

test("check passes, fails and is unsure", async () => {
  assert.equal((await d.check(KEY, card({ result: "x" }), async () => checkAnswers()))[0], "completed");
  assert.equal((await d.check(KEY, card({ result: "x" }), async () => checkAnswers({ asks_action: 0.9 })))[0], "input-required");
  assert.match((await d.check(KEY, card({ result: "x" }), async () => checkAnswers({ unmet: 0.5 })))[1], /unsure/);
});

test("Jev through the TypeSafe key is tried first, Workers AI untouched", async () => {
  let fetched, sent, ran = false;
  const env = { TYPESAFE_API_KEY: "k", AI: { run: async () => { ran = true; return { answers: {} }; } } };
  const fetchFn = async (url, init) => { fetched = url; sent = init; return { ok: true, status: 200, json: async () => ({ answers: checkAnswers() }) }; };
  const [status] = await d.check(env, card({ result: "x" }), (e, s, q) => d.askJev(e, s, q, fetchFn));
  assert.equal(fetched, "https://api.typesafe.ai/v1/systemone");
  assert.equal(sent.headers.Authorization, "Bearer k");
  assert.equal(JSON.parse(sent.body).model, "jev-latest");
  assert.equal(ran, false);
  assert.equal(status, "completed");
});

test("Clef on Workers AI is the backup when TypeSafe fails", async () => {
  let called, body;
  const env = { TYPESAFE_API_KEY: "k", AI: { run: async (model, b, opts) => { called = model; body = b; assert.equal(opts, undefined); return { answers: checkAnswers() }; } } };
  const answers = await d.askJev(env, "s", {}, async () => ({ ok: false, status: 500 }));
  assert.equal(called, "@cf/cloudflare/clef");
  assert.equal(body.model, "clef");
  assert.ok(answers.unmet);
});

test("a TypeSafe network error also falls back", async () => {
  const env = { TYPESAFE_API_KEY: "k", AI: { run: async () => ({ answers: checkAnswers() }) } };
  const answers = await d.askJev(env, "s", {}, async () => { throw new Error("connect timeout"); });
  assert.ok(answers.unmet);
});

test("without a key, Clef on Workers AI answers alone", async () => {
  let called;
  const env = { AI: { run: async (m) => { called = m; return { answers: checkAnswers() }; } } };
  await d.askJev(env, "s", {}, async () => { throw new Error("nothing should be fetched"); });
  assert.equal(called, "@cf/cloudflare/clef");
});

test("both failing names both errors", async () => {
  const env = { TYPESAFE_API_KEY: "k", AI: { run: async () => { throw new Error("payment defaulted"); } } };
  const fetchFn = async () => ({ ok: false, status: 402 });
  await assert.rejects(d.askJev(env, "s", {}, fetchFn), /TypeSafe returned HTTP 402; Workers AI: payment defaulted/);
});

test("TypeSafe with no Workers AI binding reports its own error", async () => {
  await assert.rejects(d.askJev({ TYPESAFE_API_KEY: "k" }, "s", {}, async () => ({ ok: false, status: 401 })), /TypeSafe returned HTTP 401/);
});

test("Workers AI failure with no key is reported", async () => {
  const env = { AI: { run: async () => { throw new Error("ai down"); } } };
  await assert.rejects(d.askJev(env, "s", {}), /ai down/);
});

test("AI_MODEL picks Clef-flash with its selector", async () => {
  const [model, body, opts] = d.aiCall({ AI_MODEL: "@cf/cloudflare/clef-flash" }, "s", {});
  assert.equal(model, "@cf/cloudflare/clef-flash");
  assert.equal(body.model, "clef-flash");
  assert.equal(opts, undefined);
});

test("third-party Jev goes through the gateway when one is set", async () => {
  const [model, body, opts] = d.aiCall({ AI_MODEL: "typesafe/jev-1.14.0", AI_GATEWAY_ID: "g1" }, "s", { q: 1 });
  assert.equal(model, "typesafe/jev-1.14.0");
  assert.equal(body.model, undefined);
  assert.deepEqual(opts, { gateway: { id: "g1" } });
});

test("old JEV_AI_MODEL var still works", async () => {
  let called;
  const env = { JEV_AI_MODEL: "typesafe/jev", AI: { run: async (m) => { called = m; return { answers: {} }; } } };
  await d.askJev(env, "s", {});
  assert.equal(called, "typesafe/jev");
});

test("effort reads the weighted score", () => {
  assert.equal(d.needsCareful({ score: 0.95, probabilities: { 0: 0.16, 1: 0.73, 2: 0.11 } }), false);
  assert.equal(d.needsCareful({ score: 1.8, probabilities: { 0: 0.05, 1: 0.15, 2: 0.8 } }), true);
  assert.equal(d.needsCareful({ score: 1.7 }), true);
  assert.equal(d.needsCareful({ score: "2", confidence: 0.9 }), true);
  assert.equal(d.needsCareful({ score: "0" }), false);
});

test("local lane falls back to claude in the cloud", async () => {
  const q = new FakeQueue();
  const lane = await d.handleSubmitted(KEY, q, card(), { ask: async () => routeAnswers({ lane: "local" }) });
  assert.equal(lane, "claude");
  assert.equal(q.updates[0][1].lane, "claude");
  assert.match(q.updates[0][1].check, /can't reach your computer/);
});

test("instinct lane waits in Notion, gets Notion-only limits, and sends nothing", async () => {
  const q = new FakeQueue();
  const lane = await d.handleSubmitted({ INSTINCT_SEND: "1", GMAIL_SCRIPT_URL: "https://script.example/exec", GMAIL_SCRIPT_SECRET: "s" },
    q, card({ lane: "instinct" }), { fetch: async () => { throw new Error("nothing should be fetched"); } });
  assert.equal(lane, "instinct (waiting)");
  assert.equal(q.updates.length, 1);
  const f = q.updates[0][1];
  assert.equal(f.lane, "instinct");
  assert.equal(f.check, d.INSTINCT_WAITING);
  assert.equal(f.limits, d.INSTINCT_LIMITS);
  assert.match(f.limits, /^Notion only/);
  assert.equal("status" in f, false);
});

test("an instinct card's own limits are kept", async () => {
  const q = new FakeQueue();
  await d.handleSubmitted({}, q, card({ lane: "instinct", limits: "Read only." }), {});
  assert.equal("limits" in q.updates[0][1], false);
});

test("auto card routed to instinct keeps the routing note and waits", async () => {
  const q = new FakeQueue();
  await d.handleSubmitted(KEY, q, card(), { ask: async () => routeAnswers({ lane: "instinct" }) });
  assert.equal(q.updates[0][1].lane, "instinct");
  assert.match(q.updates[0][1].check, /route: jev=instinct[\s\S]*waiting in Notion for Instinct/);
});

test("runOnce notes a new instinct card once, then leaves it to Instinct", async () => {
  const fresh = new FakeQueue({ submitted: [card({ lane: "instinct" })] });
  await d.runOnce({}, { queue: fresh });
  assert.equal(fresh.updates.length, 1);
  for (const check of [d.INSTINCT_WAITING, "instinct: mailed to Instinct, waiting for it to pick it up"]) {
    const q = new FakeQueue({ submitted: [card({ lane: "instinct", check })] });
    await d.runOnce({}, { queue: q });
    assert.equal(q.updates.length, 0);
  }
});

test("code lane opens an issue when configured", async () => {
  const q = new FakeQueue();
  const env = { CODE_LANE_REPO: "o/r", GITHUB_TOKEN: "t" };
  const fetch = async (url) => ({ ok: true, json: async () => ({ html_url: `${url}/1` }) });
  await d.handleSubmitted(env, q, card({ lane: "code" }), { fetch });
  assert.match(q.updates[0][1].check, /issue https:\/\/api.github.com\/repos\/o\/r\/issues\/1/);
});

test("runOnce skips claude cards and checks unchecked results once", async () => {
  const q = new FakeQueue({
    submitted: [card({ lane: "claude" })],
    completed: [card({ page_id: "c1", status: "completed", result: "x" }),
                card({ page_id: "c2", status: "completed", result: "y", check: "check: done" })],
  });
  await d.runOnce(KEY, { queue: q, ask: async () => checkAnswers() });
  assert.deepEqual(q.updates.map((u) => u[0]), ["c1"]);
  assert.equal(q.updates[0][1].status, "completed");
});

test("Queue reads cards and caps Result at 500 characters", async () => {
  const calls = [];
  const fetch = async (url, init) => {
    calls.push([url, init && init.body ? JSON.parse(init.body) : null]);
    if (url.endsWith("/query")) {
      return { ok: true, json: async () => ({ results: [{ id: "abc", properties: {
        Title: { type: "title", title: [{ plain_text: "Hi" }] },
        ID: { type: "unique_id", unique_id: { prefix: "AQ", number: 7 } },
      } }] }) };
    }
    return { ok: true, json: async () => ({}) };
  };
  const q = new d.Queue({ NOTION_TOKEN: "t", NOTION_QUEUE_DB: "db" }, fetch);
  const [c] = await q.cards("submitted");
  assert.equal(c.id, "AQ-7");
  assert.equal(c.lane, "auto");
  await q.update("abc", { result: "x".repeat(900) });
  assert.equal(calls[1][1].properties.Result.rich_text[0].text.content.length, 500);
  await q.update("abc", { limits: "Notion only." });
  assert.equal(calls[2][1].properties.Limits.rich_text[0].text.content, "Notion only.");
});

test("Queue needs its secrets", () => {
  assert.throws(() => new d.Queue({}), /NOTION_TOKEN/);
});

test("Queue calls fetch unbound, as Workers require", async () => {
  // Workers' fetch throws "Illegal invocation" when called with another `this`.
  function strictFetch() {
    if (this !== undefined && this !== globalThis) throw new TypeError("Illegal invocation");
    return Promise.resolve({ ok: true, status: 200, json: async () => ({ results: [] }) });
  }
  const q = new d.Queue({ NOTION_TOKEN: "t", NOTION_QUEUE_DB: "db" }, strictFetch);
  assert.deepEqual(await q.cards("submitted"), []);
});

test("the result check allows answers from the worker's own knowledge", () => {
  assert.match(d.CHECKS.unsupported, /contradicts the inputs/);
  assert.match(d.CHECKS.unsupported, /own knowledge/);
});
