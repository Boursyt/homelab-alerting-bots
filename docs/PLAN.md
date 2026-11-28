# Plan

## 0. Discord (by hand)
1. https://discord.com/developers/applications → New Application → Bot → Reset Token (shown once, keep it out of git).
2. Invite: `https://discord.com/oauth2/authorize?client_id=<APP_ID>&scope=bot&permissions=3072` (View Channel + Send Messages).
3. Discord → Settings → Advanced → Developer Mode, then right click a channel → Copy Channel ID.
4. Create one channel per topic (infra, backups, gitops, apps, storage) and a default one.

## 1. Skeleton
- Python 3.13, FastAPI, httpx, pydantic-settings, uv, pytest, ruff.
- `src/alerting_bots/`: `config.py`, `discord.py`, `alerts.py`, `main.py`.

## 2. Config (env only, nothing hard-coded)
- `DISCORD_TOKEN`, `WEBHOOK_TOKEN` (bearer on our endpoints).
- `ROUTES` (JSON): `{"alerts": {"infra": "<id>", "backups": "<id>", "default": "<id>"}, "releases": {"default": "<id>"}}`.
- `ROUTE_LABEL` (default `topic`): the alert label used to pick the channel.
- `ROLE` (`api` or `scheduler`), `DATABASE_URL`, `RELEASES_CRON`, `REMINDER_CRON`, `WATCH`.

## 3. Alerts entrypoint
- `POST /api/v2/alerts`: Alertmanager format (vmalert, Prometheus).
- One embed per alert: red firing, green resolved; fields = labels; unknown topic → `default`.
- Discord REST client with 429 retry. Tests with a mocked Discord.

## 4. Image and CI
- Non-root Dockerfile. CI: ruff, pytest, build with kaniko, push to the registry.

## 5. Deploy in the homelab
- Deployment + Service + SOPS Secret (token, routes) in the homelab repo, 2 replicas.
- vmalert: set `notifier.url` to the bot, drop `notifier.blackhole`.

## 6. Scheduler (in the code, no hand-made CronJob)
- Built-in scheduler (APScheduler), jobs and cron expressions set by env: `RELEASES_CRON`, `REMINDER_CRON`.
- Runs in a single dedicated instance (`ROLE=scheduler`, 1 replica); the webhook instances (`ROLE=api`) scale freely.
- State (last release seen, last reminder) in PostgreSQL via `DATABASE_URL`.

## 7. Releases and reminder
- Watch list in the config (`WATCH`, JSON): GitHub repos (k3s, Flux, GitLab chart…), each with an optional "current version" source (k3s: node versions through the Kubernetes API).
- New release → message in `releases`.
- Reminder: every second Sunday, posts what is still behind (latest release newer than the current version) in `releases`; silent when everything is up to date.

## 8. Reuse
- README: env table, vmalert and Alertmanager examples, docker run example.
