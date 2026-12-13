// Push instead of waiting for the schedule:
// - POST /notion-webhook: Notion calls it when a page in the Agent Queue is
//   created or changed. Signed with the subscription's verification token.
// - POST /bump: any agent with the BUMP_TOKEN secret can ask for a run now.
// Both answer at once and run the dispatcher in the background. A burst of
// events in one Worker instance turns into one run, plus one more if events
// came in while it ran.

export const DEBOUNCE_MS = 3000;
const PAGE_EVENTS = new Set(["page.created", "page.properties_updated", "page.undeleted", "page.moved"]);

const enc = new TextEncoder();
const bare = (id) => String(id || "").replace(/-/g, "").toLowerCase();

export function sameText(a, b) {
  const x = enc.encode(String(a));
  const y = enc.encode(String(b));
  let diff = x.length ^ y.length;
  for (let i = 0; i < Math.max(x.length, y.length); i++) diff |= (x[i] || 0) ^ (y[i] || 0);
  return diff === 0;
}

export async function notionSignature(secret, rawBody) {
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", key, enc.encode(rawBody)));
  return "sha256=" + [...mac].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// Is this event about a card in the queue, made by someone other than the Worker?
export function isQueueEvent(env, event, selfId = "") {
  if (!PAGE_EVENTS.has(event.type)) return false;
  const parent = (event.data && event.data.parent) || {};
  const ids = [parent.id, parent.data_source_id].map(bare);
  const wanted = [env.NOTION_QUEUE_DB, env.NOTION_QUEUE_SOURCE].map(bare).filter(Boolean);
  if (!wanted.some((w) => ids.includes(w))) return false;
  const authors = event.authors || [];
  if (selfId && authors.length && authors.every((a) => bare(a.id) === bare(selfId))) return false;
  return true;
}

export class Bumper {
  constructor(run, delay = DEBOUNCE_MS) {
    this.run = run;
    this.delay = delay;
    this.current = null;
    this.again = false;
  }

  bump() {
    if (this.current) {
      this.again = true;
      return this.current;
    }
    this.current = (async () => {
      const results = [];
      try {
        do {
          this.again = false;
          if (this.delay) await new Promise((r) => setTimeout(r, this.delay));
          results.push(await this.run());
        } while (this.again);
      } finally {
        this.current = null;
      }
      return results;
    })();
    return this.current;
  }
}

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

// deps: { bump(), selfId() } so tests don't need Notion.
export async function handleNotionWebhook(request, env, ctx, deps) {
  const raw = await request.text();
  let event;
  try {
    event = JSON.parse(raw);
  } catch {
    return json({ error: "bad json" }, 400);
  }
  if (!env.NOTION_WEBHOOK_SECRET) {
    // One-time handshake: Notion sends the token here before the secret exists.
    if (event.verification_token) {
      console.log(JSON.stringify({ notion_verification_token: event.verification_token }));
      return json({ ok: true });
    }
    return json({ error: "set the NOTION_WEBHOOK_SECRET secret" }, 503);
  }
  const sig = request.headers.get("X-Notion-Signature") || "";
  if (!sameText(sig, await notionSignature(env.NOTION_WEBHOOK_SECRET, raw))) return json({ error: "bad signature" }, 401);
  if (event.verification_token) return json({ ok: true });
  let selfId = "";
  try {
    selfId = await deps.selfId();
  } catch {
    // Without it the Worker may run once more after its own edits, which is harmless.
  }
  if (!isQueueEvent(env, event, selfId)) return json({ ok: true, ran: false });
  ctx.waitUntil(deps.bump());
  return json({ ok: true, ran: true }, 202);
}

export async function handleBump(request, env, ctx, deps) {
  if (!env.BUMP_TOKEN) return new Response("Not found", { status: 404 });
  const auth = request.headers.get("Authorization") || "";
  if (!sameText(auth, `Bearer ${env.BUMP_TOKEN}`)) return json({ error: "unauthorized" }, 401);
  ctx.waitUntil(deps.bump());
  return json({ ok: true }, 202);
}
