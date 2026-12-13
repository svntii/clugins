# Agent Queue dispatcher on Cloudflare

Runs the dispatcher every 5 minutes on Cloudflare Workers' free plan, so
nothing runs on your computer. Same rules as `../docs/agent-handoff.md`.

What changes in the cloud:

- **local lane**: a Worker can't reach your computer, so local cards go to the claude lane with a note.
- **Jev**: uses the Workers AI binding (`typesafe/jev`), so no TypeSafe key is needed. A `TYPESAFE_API_KEY` secret, if set, is used instead.
- **instinct lane**: Instinct reads the queue in Notion itself (see "Instinct as a worker" in `../docs/agent-handoff.md`). The Worker routes cards to it and leaves them `submitted` with the note "instinct: waiting for Instinct to pick it up". Mailing cards instead is optional, below.
- **code lane**: opens a GitHub issue if you set `CODE_LANE_REPO` and a `GITHUB_TOKEN` secret.

The Worker has no public URL (`workers_dev = false`). `/mcp` is reserved for the
MCP endpoint in the design, which isn't built yet.

## Setup, with nothing on your computer

1. Make a free Cloudflare account at dash.cloudflare.com.
2. In Notion, make an internal integration (Settings > Connections > Develop or manage integrations), copy its token, then open the Agent Queue database and add the integration under ... > Connections. Share nothing else with it.
3. In Cloudflare, go to Workers & Pages > Create > Import a repository and pick `svntii/clugins`. Name the Worker `clugins`, to match `name` in `wrangler.toml`.
   - Deploy command: `npx wrangler deploy`
   - Then in the Worker, open Settings > Build and set **Root directory** to `plugins/agent-handoff/cloudflare`. Left at the repo root, the build fails with "Could not detect a directory containing static files".
4. In the new Worker, open Settings > Variables and Secrets and add these as **Secret**:
   - `NOTION_TOKEN`: the integration token.
   - `NOTION_QUEUE_DB`: the 32-character id in the Agent Queue's link.
5. Deploy again so the secrets take effect. From then on, each merge to `main` redeploys.

Check it: the Worker's settings list the 5-minute cron trigger, and its
Observability logs show each run as `{"cron": "...", "cards": [...]}`.

## Optional

- `TYPESAFE_API_KEY` (secret): use TypeSafe's API instead of Workers AI.
- Code lane: set `CODE_LANE_REPO` in `wrangler.toml` and add a `GITHUB_TOKEN` secret that can only open issues in that repo.
- Mail cards to Instinct instead of having it read Notion: verify the Instinct address under Email > Email Routing, add `INSTINCT_ADDRESS` and `MAIL_FROM` (an address on a domain you route through Cloudflare) as secrets, uncomment `[[send_email]]` and set `INSTINCT_SEND = "1"` in `wrangler.toml`.

## With the CLI instead

From any clone: `npx wrangler login`, then `npx wrangler secret put NOTION_TOKEN`,
`npx wrangler secret put NOTION_QUEUE_DB`, then `npx wrangler deploy`.

## Tests

`npm test` (Node 20+, no installs needed).

## Free plan limits

100,000 requests a day and 10 ms of CPU per run; waiting on Notion or Jev doesn't
count as CPU. Each run handles at most 10 cards per status to stay under 50
subrequests. Every 5 minutes is 288 runs a day, well inside the free plan. Workers AI's free allowance is 10,000 neurons a day.
