import { test } from "node:test";
import assert from "node:assert/strict";
import { sendViaScript, scriptReady } from "../src/mail.js";

const ENV = { GMAIL_SCRIPT_URL: "https://script.example/exec", GMAIL_SCRIPT_SECRET: "s3cret" };
const answer = (text, ok = true, status = 200) => async () => ({ ok, status, text: async () => text });

test("posts secret, subject and body, follows the redirect, and accepts 'sent'", async () => {
  let call;
  const fetchFn = async (url, init) => { call = { url, init }; return { ok: true, status: 200, text: async () => "sent\n" }; };
  assert.equal(await sendViaScript(ENV, "[AQ-1] Hi\r\nBcc: x", "body", fetchFn), true);
  assert.equal(call.url, ENV.GMAIL_SCRIPT_URL);
  assert.equal(call.init.redirect, "follow");
  const sent = JSON.parse(call.init.body);
  assert.deepEqual(sent, { secret: "s3cret", subject: "[AQ-1] Hi Bcc: x", body: "body" });
});

test("anything but 'sent' is a failure", async () => {
  await assert.rejects(sendViaScript(ENV, "s", "b", answer("forbidden")), /forbidden/);
  await assert.rejects(sendViaScript(ENV, "s", "b", answer("<html>error</html>")), /mail script answered/);
  await assert.rejects(sendViaScript(ENV, "s", "b", answer("", false, 500)), /HTTP 500/);
});

test("needs both secrets", () => {
  assert.equal(scriptReady({ GMAIL_SCRIPT_URL: "u" }), false);
  assert.equal(scriptReady(ENV), true);
});
