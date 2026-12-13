// Mail through a Google Apps Script web app in the user's own Google account
// (../apps-script/instinct-mail.gs). The script holds the Instinct address, so
// the Worker never sends one. Secrets: GMAIL_SCRIPT_URL, GMAIL_SCRIPT_SECRET.

export function scriptReady(env) {
  return Boolean(env.GMAIL_SCRIPT_URL && env.GMAIL_SCRIPT_SECRET);
}

export async function sendViaScript(env, subject, body, fetchFn = fetch) {
  // Apps Script answers with a redirect to the result, so follow it.
  const res = await fetchFn(env.GMAIL_SCRIPT_URL, {
    method: "POST",
    redirect: "follow",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      secret: env.GMAIL_SCRIPT_SECRET,
      subject: String(subject || "").replace(/[\r\n]+/g, " "),
      body: String(body || ""),
    }),
  });
  const text = (await res.text()).trim();
  if (!res.ok || text !== "sent") throw new Error(`mail script answered ${res.ok ? JSON.stringify(text.slice(0, 40)) : `HTTP ${res.status}`}`);
  return true;
}
