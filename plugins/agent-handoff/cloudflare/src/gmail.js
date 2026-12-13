// Mail through the user's own Gmail with the Gmail API (gmail.send scope only).
// Secrets: GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET, GMAIL_REFRESH_TOKEN.
// The only recipient is the INSTINCT_ADDRESS secret, never an address from a card.

const TOKEN_URL = "https://oauth2.googleapis.com/token";
const SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send";

let cached = null; // { token, expires } per isolate

export function gmailReady(env) {
  return Boolean(env.GMAIL_CLIENT_ID && env.GMAIL_CLIENT_SECRET && env.GMAIL_REFRESH_TOKEN);
}

export function resetTokenCache() {
  cached = null;
}

export async function accessToken(env, fetchFn = fetch, now = Date.now()) {
  if (cached && cached.expires > now + 60_000) return cached.token;
  const res = await fetchFn(TOKEN_URL, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      client_id: env.GMAIL_CLIENT_ID,
      client_secret: env.GMAIL_CLIENT_SECRET,
      refresh_token: env.GMAIL_REFRESH_TOKEN,
      grant_type: "refresh_token",
    }).toString(),
  });
  if (!res.ok) throw new Error(`Google sign-in returned HTTP ${res.status}`);
  const data = await res.json();
  cached = { token: data.access_token, expires: now + (data.expires_in || 3600) * 1000 };
  return cached.token;
}

const oneLine = (s) => String(s || "").replace(/[\r\n]+/g, " ").trim();

function b64(bytes) {
  let s = "";
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s);
}
const utf8 = (s) => new TextEncoder().encode(s);
const b64url = (s) => b64(utf8(s)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

// RFC 2047 so titles with accents or emoji survive.
export function encodeSubject(s) {
  const line = oneLine(s);
  return /^[\x20-\x7e]*$/.test(line) ? line : `=?UTF-8?B?${b64(utf8(line))}?=`;
}

export function rawMessage(to, subject, body) {
  const addr = oneLine(to);
  if (!/^[^\s@<>,;"]+@[^\s@<>,;"]+$/.test(addr)) throw new Error("INSTINCT_ADDRESS is not a plain email address");
  return [
    `To: ${addr}`,
    `Subject: ${encodeSubject(subject)}`,
    "MIME-Version: 1.0",
    "Content-Type: text/plain; charset=utf-8",
    "Content-Transfer-Encoding: base64",
    "",
    b64(utf8(body)).replace(/.{76}/g, "$&\r\n"),
  ].join("\r\n");
}

export async function sendGmail(env, to, subject, body, fetchFn = fetch) {
  const token = await accessToken(env, fetchFn);
  const res = await fetchFn(SEND_URL, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ raw: b64url(rawMessage(to, subject, body)) }),
  });
  if (!res.ok) throw new Error(`Gmail returned HTTP ${res.status}`);
  return (await res.json()).id;
}
