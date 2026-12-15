# Agent Queue dispatcher on Cloudflare

Runs the dispatcher on Cloudflare Workers' free plan, so nothing runs on your
computer. Same rules as `../docs/agent-handoff.md`.

It runs when something happens, not on a timer:

- **Notion webhook**: Notion calls the Worker when a card is added or changed, and the Worker runs right away. Notion usually delivers within a minute.
- **Bump**: any agent with the `BUMP_TOKEN` secret can `POST /bump` to start a run.
- **Schedule**: every 30 minutes as a backup, in case a webhook is missed.

A burst of changes becomes one run. The Worker ignores the changes it makes itself.

What changes in the cloud:

- **local lane**: a Worker can't reach your computer, so local cards go to the claude lane with a note.
- **Router and checker**: TypeSafe's Jev, called directly with the `TYPESAFE_API_KEY` secret. If that call fails, the Worker asks Cloudflare's Clef on Workers AI (`@cf/cloudflare/clef`), which takes the same questions, needs no key and costs about 7 of the free plan's 10,000 daily Workers AI units per call. Without the key, Clef answers every call. Fallbacks show in Observability as `typesafe_failed`, and a failed Clef call as `workers_ai_failed`.
- **instinct lane**: Instinct claims its cards in Notion and takes work from nowhere else (see "Instinct as a worker" in `../docs/agent-handoff.md`). The Worker routes cards to it, leaves them `submitted`, and gives a card with no Limits the Notion-only line Instinct asks for.
- **code lane**: opens a GitHub issue if you set `CODE_LANE_REPO` and a `GITHUB_TOKEN` secret.

The Worker has a public `workers.dev` address so Notion can reach it. It answers
only `/health`, `/notion-webhook` (refused unless Notion's signature matches) and
`/bump` (refused without the token). Find the address in the Worker under
Settings > Domains & Routes. It looks like `https://clugins.<your-subdomain>.workers.dev`.
`/mcp` is reserved for the MCP endpoint in the design, which isn't built yet.

## Setup, with nothing on your computer

1. Make a free Cloudflare account at dash.cloudflare.com.
2. In Notion, make an internal integration (Settings > Connections > Develop or manage integrations), copy its token, then open the Agent Queue database and add the integration under ... > Connections. Share nothing else with it.
3. In Cloudflare, go to Workers & Pages > Create > Import a repository and pick `svntii/clugins`. Name the Worker `clugins`, to match `name` in `wrangler.toml`.
   - Deploy command: `npx wrangler deploy`
   - Then in the Worker, open Settings > Build and set **Root directory** to `plugins/agent-handoff/cloudflare`, for production and for other branches. Left at the repo root, the build fails with "Could not detect a directory containing static files", and pull request previews fail with "missing a `previews` block".
4. In the new Worker, open Settings > Variables and Secrets and add these as **Secret**:
   - `NOTION_TOKEN`: the integration token.
   - `NOTION_QUEUE_DB`: the 32-character id in the Agent Queue's link.
5. Deploy again so the secrets take effect. From then on, each merge to `main` redeploys.

Check it: the Worker's settings list the 30-minute cron trigger, and its
Observability logs show each run as `{"cron": "...", "cards": [...]}`.

## Push from Notion (webhook)

1. Open Notion's connection settings (app.notion.com/developers/connections, or Settings > Connections > Develop or manage integrations) and pick the same integration whose token is in `NOTION_TOKEN`.
2. Open the **Webhooks** tab and click **Create a subscription**.
   - Webhook URL: your Worker's address plus `/notion-webhook`.
   - Events: **Page created** and **Page properties updated**. Page undeleted and Page moved are optional.
3. Notion sends a one-time verification token to the Worker. Open the Worker's **Observability > Logs** and find the line with `notion_verification_token`. Copy the value.
4. In the Worker, open Settings > Variables and Secrets and add it as the secret `NOTION_WEBHOOK_SECRET`.
5. Back in Notion's Webhooks tab, click **Verify**, paste the same token and click **Verify subscription**.
6. Test it: change a card in the Agent Queue. Within a minute or two the logs show `{"bump": true, "cards": [...]}`.

Until step 4, the Worker only accepts that one handshake. After it, any request
without Notion's signature is refused.

## Bump from an agent

Add a secret `BUMP_TOKEN`, a long random string (for example from `openssl rand -hex 32`).
An agent that just added a card can then start a run:

```
curl -X POST -H "Authorization: Bearer $BUMP_TOKEN" https://clugins.<your-subdomain>.workers.dev/bump
```

Without `BUMP_TOKEN`, `/bump` doesn't exist.

## Dashboard variables

`wrangler.toml` has `keep_vars = true` and no `[vars]` block, so variables you
set in the dashboard stay through every deploy from GitHub. Keep it that way: a
value added to `wrangler.toml` would replace the dashboard's on each deploy.

## Optional

- `TYPESAFE_API_KEY` (secret): makes Jev the router and checker, with Clef as its backup. Without it, Clef does the job alone.
- `AI_MODEL` (Text variable): picks the Workers AI backup. `@cf/cloudflare/clef-flash` is faster and uses about a sixth of the allowance, with somewhat rougher answers.
- Jev on Workers AI: `typesafe/jev-1.14.0` is a third-party model, so Cloudflare runs it only through an AI Gateway paid from prepaid credits. Without them every call fails with a payment error. To use it, create a gateway under AI > AI Gateway, add credits under its billing, then set the Text variables `AI_MODEL` to `typesafe/jev-1.14.0` and `AI_GATEWAY_ID` to the gateway's name.
- Code lane: add a **Text** variable `CODE_LANE_REPO` (owner/repo) in the dashboard and add a `GITHUB_TOKEN` secret that can only open issues in that repo.

## With the CLI instead

From any clone: `npx wrangler login`, then `npx wrangler secret put NOTION_TOKEN`,
`npx wrangler secret put NOTION_QUEUE_DB`, then `npx wrangler deploy`.

## Tests

`npm test` (Node 20+, no installs needed).

## Free plan limits

100,000 requests a day and 10 ms of CPU per run; waiting on Notion or Workers AI
doesn't count as CPU. Each run handles at most 10 cards per status to stay under
50 subrequests. The backup schedule is 48 runs a day, and each webhook or bump
adds one, well inside the free plan. Jev calls are billed by TypeSafe on your key; Clef calls come out of the free daily Workers AI allowance.
