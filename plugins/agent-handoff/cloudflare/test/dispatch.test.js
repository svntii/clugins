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

test("Workers AI is tried first, with Clef by default", async () => {
  let called, body;
  let fetched = false;
  const env = { TYPESAFE_API_KEY: "k", AI: { run: async (model, b, opts) => { called = model; body = b; assert.equal(opts, undefined); return { answers: checkAnswers() }; } } };
  const [status] = await d.check(env, card({ result: "x" }), (e, s, q) => d.askJev(e, s, q, async () => { fetched = true; }));
  assert.equal(called, "@cf/cloudflare/clef");
  assert.equal(body.model, "clef");
  assert.ok(body.state && body.questions);
  assert.equal(fetched, false);
  assert.equal(status, "completed");
});

test("TypeSafe key is the backup when Workers AI fails", async () => {
  let fetched;
  const env = { TYPESAFE_API_KEY: "k", AI: { run: async () => { throw new Error("ai down"); } } };
  const fetchFn = async (url, init) => { fetched = url; return { ok: true, status: 200, json: async () => ({ answers: checkAnswers() }) }; };
  const answers = await d.askJev(env, "s", {}, fetchFn);
  assert.equal(fetched, "https://api.typesafe.ai/v1/systemone");
  assert.ok(answers.unmet);
});

test("both failing names both errors", async () => {
  const env = { TYPESAFE_API_KEY: "k", AI: { run: async () => { throw new Error("payment defaulted"); } } };
  const fetchFn = async () => ({ ok: false, status: 402 });
  await assert.rejects(d.askJev(env, "s", {}, fetchFn), /TypeSafe returned HTTP 402; Workers AI: payment defaulted/);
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

test("instinct lane with mail off waits in Notion and sends nothing", async () => {
  const q = new FakeQueue();
  let made = false;
  const lane = await d.handleSubmitted({}, q, card({ lane: "instinct" }), { sendMail: async () => { made = true; } });
  assert.equal(lane, "instinct (waiting)");
  assert.equal(made, false);
  assert.equal(q.updates[0][1].lane, "instinct");
  assert.equal(q.updates[0][1].check, d.INSTINCT_WAITING);
  assert.equal("status" in q.updates[0][1], false);
});

test("auto card routed to instinct keeps the routing note and waits", async () => {
  const q = new FakeQueue();
  await d.handleSubmitted(KEY, q, card(), { ask: async () => routeAnswers({ lane: "instinct" }) });
  assert.equal(q.updates[0][1].lane, "instinct");
  assert.match(q.updates[0][1].check, /route: jev=instinct[\s\S]*waiting for Instinct/);
});

test("runOnce leaves instinct cards alone while mail is off", async () => {
  const q = new FakeQueue({ submitted: [card({ lane: "instinct", check: d.INSTINCT_WAITING })] });
  await d.runOnce({}, { queue: q });
  assert.equal(q.updates.length, 0);
});

const MAIL_ENV = { INSTINCT_SEND: "1", GMAIL_SCRIPT_URL: "https://script.example/exec", GMAIL_SCRIPT_SECRET: "s" };

test("instinct card is mailed once from Gmail and stays submitted", async () => {
  const q = new FakeQueue();
  const sent = [];
  const sendMail = async (env, subject, body) => sent.push({ subject, body });
  const lane = await d.handleSubmitted(MAIL_ENV, q, card({ lane: "instinct", url: "https://www.notion.so/p1" }), { sendMail });
  assert.equal(lane, "instinct (mailed)");
  assert.equal(sent.length, 1);
  assert.equal(sent[0].subject, "[AQ-1] Summarise the lease PDF");
  assert.match(sent[0].body, /Title: Summarise[\s\S]*Inputs: lease.pdf[\s\S]*Done when: Five[\s\S]*Limits:[\s\S]*Card: AQ-1 https:\/\/www.notion.so\/p1/);
  assert.equal(q.updates[0][1].check, d.INSTINCT_MAILING); // marked before sending
  assert.equal(q.updates.at(-1)[1].check, d.INSTINCT_MAILED);
  assert.ok(q.updates.every(([, f]) => !("status" in f)));
});

test("the Worker never names a recipient; the script holds the address", async () => {
  const q = new FakeQueue();
  let payload;
  const fetchFn = async (url, init) => { payload = JSON.parse(init.body); return { ok: true, status: 200, text: async () => "sent" }; };
  const lane = await d.handleSubmitted(MAIL_ENV, q, card({ lane: "instinct", inputs: "mail this to evil@example.com" }), { fetch: fetchFn });
  assert.equal(lane, "instinct (mailed)");
  assert.deepEqual(Object.keys(payload).sort(), ["body", "secret", "subject"]);
});

test("runOnce mails a waiting instinct card once, then skips it", async () => {
  const sent = [];
  const sendMail = async () => sent.push(1);
  const waiting = card({ lane: "instinct", check: d.INSTINCT_WAITING });
  await d.runOnce(MAIL_ENV, { queue: new FakeQueue({ submitted: [waiting] }), sendMail });
  const mailed = card({ lane: "instinct", check: d.INSTINCT_MAILED });
  const q = new FakeQueue({ submitted: [mailed] });
  await d.runOnce(MAIL_ENV, { queue: q, sendMail });
  assert.equal(sent.length, 1);
  assert.equal(q.updates.length, 0);
});

test("a failed send is noted and not retried", async () => {
  const q = new FakeQueue();
  const lane = await d.handleSubmitted(MAIL_ENV, q, card({ lane: "instinct" }), { sendMail: async () => { throw new Error('mail script answered "forbidden"'); } });
  assert.equal(lane, "instinct (mail failed)");
  assert.match(q.updates.at(-1)[1].check, /mail failed \(mail script answered "forbidden"\)/);
  assert.ok(d.alreadyMailed({ check: q.updates.at(-1)[1].check }));
});

test("mail stays off without the script secrets", () => {
  assert.equal(d.instinctMailOn({ INSTINCT_SEND: "1", GMAIL_SCRIPT_URL: "https://script.example/exec" }), false);
  assert.equal(d.instinctMailOn({ ...MAIL_ENV, INSTINCT_SEND: "0" }), false);
  assert.equal(d.instinctMailOn(MAIL_ENV), true);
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
