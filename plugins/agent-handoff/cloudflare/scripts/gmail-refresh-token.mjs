// One-time helper: gets a Gmail refresh token (gmail.send scope only) for the
// Worker's GMAIL_REFRESH_TOKEN secret. Run it on your own computer:
//
//   GMAIL_CLIENT_ID=... GMAIL_CLIENT_SECRET=... node scripts/gmail-refresh-token.mjs
//
// It opens nothing by itself: it prints a Google link, you sign in and allow
// "Send email on your behalf", and Google sends you back to this script on
// 127.0.0.1. It prints the refresh token once. Paste it straight into
// Cloudflare (or `npx wrangler secret put GMAIL_REFRESH_TOKEN`), nowhere else.
import { createServer } from "node:http";
import { randomBytes, createHash } from "node:crypto";

const id = process.env.GMAIL_CLIENT_ID;
const secret = process.env.GMAIL_CLIENT_SECRET;
if (!id || !secret) {
  console.error("Set GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET (from your Google Cloud Desktop app client).");
  process.exit(1);
}

const b64url = (buf) => buf.toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const verifier = b64url(randomBytes(32));
const challenge = b64url(createHash("sha256").update(verifier).digest());
const state = b64url(randomBytes(16));

const server = createServer(async (req, res) => {
  const url = new URL(req.url, "http://127.0.0.1");
  if (url.pathname !== "/") return res.writeHead(404).end();
  if (url.searchParams.get("state") !== state || !url.searchParams.get("code")) {
    res.writeHead(400).end("Sign-in failed or was cancelled. You can close this tab.");
    console.error("No code from Google:", url.searchParams.get("error") || "state mismatch");
    return server.close();
  }
  const r = await fetch("https://oauth2.googleapis.com/token", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      code: url.searchParams.get("code"),
      client_id: id,
      client_secret: secret,
      redirect_uri: redirect,
      grant_type: "authorization_code",
      code_verifier: verifier,
    }),
  });
  const data = await r.json();
  res.writeHead(200).end("Done. You can close this tab and go back to the terminal.");
  if (!data.refresh_token) console.error("Google returned no refresh token:", data.error || data);
  else console.log("\nGMAIL_REFRESH_TOKEN (paste into Cloudflare as a secret, then clear your terminal):\n" + data.refresh_token + "\n");
  server.close();
});

let redirect;
server.listen(0, "127.0.0.1", () => {
  redirect = `http://127.0.0.1:${server.address().port}/`;
  const auth = new URL("https://accounts.google.com/o/oauth2/v2/auth");
  auth.search = new URLSearchParams({
    client_id: id,
    redirect_uri: redirect,
    response_type: "code",
    scope: "https://www.googleapis.com/auth/gmail.send",
    access_type: "offline",
    prompt: "consent",
    code_challenge: challenge,
    code_challenge_method: "S256",
    state,
  }).toString();
  console.log("Open this link in your browser and sign in with the Gmail account that should send the cards:\n\n" + auth + "\n");
});
