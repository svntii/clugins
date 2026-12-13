import { runOnce, Queue } from "./dispatch.js";
import { Bumper, handleBump, handleNotionWebhook } from "./push.js";

let bumper = null;
let self = null;

function getBumper(env) {
  if (!bumper) bumper = new Bumper();
  bumper.run = async () => {
    const log = await runOnce(env);
    console.log(JSON.stringify({ bump: true, cards: log }));
    return log;
  };
  return bumper;
}

// The Notion bot user this Worker writes as, so its own edits don't start runs.
async function selfId(env) {
  if (self === null) self = (await new Queue(env).call("GET", "/users/me")).id || "";
  return self;
}

export default {
  // Backup schedule in wrangler.toml, in case a webhook is missed.
  async scheduled(controller, env, ctx) {
    const log = await runOnce(env);
    console.log(JSON.stringify({ cron: controller.cron, cards: log }));
  },

  async fetch(request, env, ctx) {
    const { pathname } = new URL(request.url);
    const deps = { bump: () => getBumper(env).bump(), selfId: () => selfId(env) };
    if (pathname === "/health") return new Response("ok");
    if (request.method === "POST" && pathname === "/notion-webhook") return handleNotionWebhook(request, env, ctx, deps);
    if (request.method === "POST" && pathname === "/bump") return handleBump(request, env, ctx, deps);
    return new Response("Not found", { status: 404 });
  },
};
