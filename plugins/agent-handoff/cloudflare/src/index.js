import { runOnce } from "./dispatch.js";

async function makeMessage(from, to, raw) {
  const { EmailMessage } = await import("cloudflare:email");
  return new EmailMessage(from, to, raw);
}

export default {
  // Runs on the cron schedule in wrangler.toml.
  async scheduled(controller, env, ctx) {
    const log = await runOnce(env, { makeMessage });
    console.log(JSON.stringify({ cron: controller.cron, cards: log }));
  },

  // No public API yet. The MCP endpoint from the design (route and check as
  // tools, behind GitHub sign-in) will live at /mcp in a later change.
  async fetch(request) {
    const { pathname } = new URL(request.url);
    if (pathname === "/health") return new Response("ok");
    return new Response("Not found", { status: 404 });
  },
};
