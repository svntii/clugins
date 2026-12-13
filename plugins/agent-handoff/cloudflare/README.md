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
- **Jev**: uses the Workers AI binding first (`typesafe/jev-1.14.0`, change it with a `JEV_AI_MODEL` var), so no TypeSafe key is needed. Cloudflare bills it at $0.042 per million input tokens, output free. A `TYPESAFE_API_KEY` secret, if set, is the backup when Workers AI fails.
- **instinct lane**: Instinct claims its cards in Notion (see "Instinct as a worker" in `../docs/agent-handoff.md`). The Worker routes cards to it and leaves them `submitted`. Once the Gmail secrets below are set, it also mails each new Instinct card from your Gmail to your Instinct inbox, once, so Instinct picks it up without waiting for its own schedule.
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

## Mail Instinct cards from your Gmail

The Worker sends with the Gmail API, with permission only to send. It sends to
one address, the `INSTINCT_ADDRESS` secret, never to an address in a card. Each
card is mailed once; its Check note then says "instinct: mailed to Instinct".
The address is a secret, not a variable, because this repo is public.

1. Go to console.cloud.google.com and make a project, for example "agent-queue".
2. Under APIs & Services > Library, find **Gmail API** and click **Enable**.
3. Open **Google Auth Platform** (the OAuth consent screen). Pick **External**, give the app a name and use your own email for the contacts.
4. Under **Data access**, add the scope `https://www.googleapis.com/auth/gmail.send`. Add nothing else.
5. Under **Audience**, click **Publish app** so it shows **In production**. In Testing mode Google ends the refresh token after 7 days and mail stops. A personal Gmail can't pick Internal. Google won't review an app only you use; when you sign in it says "Google hasn't verified this app", and you continue under **Advanced**.
6. Under **Clients**, click **Create client**, pick **Desktop app** and keep the client ID and client secret.
7. On your computer, from a clone of this repo, run once:
   ```
   cd plugins/agent-handoff/cloudflare
   GMAIL_CLIENT_ID=... GMAIL_CLIENT_SECRET=... node scripts/gmail-refresh-token.mjs
   ```
   Open the link it prints, sign in with the Gmail account that should send, and allow sending. It prints the refresh token.
8. In the Worker, open Settings > Variables and Secrets and add these as **Secret**: `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, `GMAIL_REFRESH_TOKEN` and `INSTINCT_ADDRESS` (your Instinct inbox). Paste them only there, not in a chat.

`INSTINCT_SEND = "1"` in `wrangler.toml` means mail starts as soon as those
four secrets exist. Set it to `"0"` to stop mail and keep the secrets.
To revoke access later, remove the app at myaccount.google.com/permissions.

## Optional

- `TYPESAFE_API_KEY` (secret): backup for when Workers AI fails.
- Code lane: set `CODE_LANE_REPO` in `wrangler.toml` and add a `GITHUB_TOKEN` secret that can only open issues in that repo.

## With the CLI instead

From any clone: `npx wrangler login`, then `npx wrangler secret put NOTION_TOKEN`,
`npx wrangler secret put NOTION_QUEUE_DB`, then `npx wrangler deploy`.

## Tests

`npm test` (Node 20+, no installs needed).

## Free plan limits

100,000 requests a day and 10 ms of CPU per run; waiting on Notion, Jev or Gmail
doesn't count as CPU. Each run handles at most 10 cards per status to stay under
50 subrequests. The backup schedule is 48 runs a day, and each webhook or bump
adds one, well inside the free plan. Jev on Workers AI is billed per token as above.
