import { test } from "node:test";
import assert from "node:assert/strict";
import * as g from "../src/gmail.js";

const ENV = { GMAIL_CLIENT_ID: "c", GMAIL_CLIENT_SECRET: "s", GMAIL_REFRESH_TOKEN: "r" };
const ok = (body) => ({ ok: true, status: 200, json: async () => body });

test("sends through the Gmail API with a refreshed token, reused within the hour", async () => {
  g.resetTokenCache();
  const calls = [];
  const fetchFn = async (url, init) => {
    calls.push({ url, init });
    return url.includes("oauth2") ? ok({ access_token: "at", expires_in: 3600 }) : ok({ id: "m1" });
  };
  assert.equal(await g.sendGmail(ENV, "inbox@example.com", "[AQ-1] Hi", "body", fetchFn), "m1");
  await g.sendGmail(ENV, "inbox@example.com", "[AQ-2] Hi", "body", fetchFn);
  assert.equal(calls.filter((c) => c.url.includes("oauth2")).length, 1);
  assert.match(calls[0].init.body, /grant_type=refresh_token/);
  const send = calls[1];
  assert.equal(send.init.headers.Authorization, "Bearer at");
  const raw = atob(JSON.parse(send.init.body).raw.replace(/-/g, "+").replace(/_/g, "/"));
  assert.match(raw, /^To: inbox@example.com\r\nSubject: \[AQ-1\] Hi\r\n/);
});

test("subject can't add headers, and non-ASCII titles are encoded", () => {
  const raw = g.rawMessage("a@b.c", "x\r\nBcc: evil@example.com", "body");
  assert.doesNotMatch(raw, /\r\nBcc:/);
  assert.match(g.encodeSubject("Café"), /^=\?UTF-8\?B\?/);
});

test("only a plain address is accepted", () => {
  assert.throws(() => g.rawMessage("a@b.c, evil@example.com", "s", "b"));
  assert.throws(() => g.rawMessage("Name <a@b.c>", "s", "b"));
});

test("a failed token refresh is reported", async () => {
  g.resetTokenCache();
  await assert.rejects(g.sendGmail(ENV, "a@b.c", "s", "b", async () => ({ ok: false, status: 400 })), /Google sign-in returned HTTP 400/);
});
