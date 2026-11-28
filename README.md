<p align="center"><img src="docs/logo.svg" alt="homelab-alerting-bots" width="140"></p>

# homelab-alerting-bots

Route alerts from vmalert or Prometheus to Discord channels. One small service, one bot token, no database, no hard-coded channel id: you create Discord channels, the service finds them by name.

- Speaks the Alertmanager **API v2** (`POST /api/v2/alerts`): point `vmalert` or Prometheus at it, nothing else to install.
- One embed per alert: red for `critical`, orange otherwise, green when resolved, labels as fields.
- The channel is chosen from an alert label (`topic` by default).
- Optional bearer token on the endpoint.

Planned: release notices for watched projects, and a recurring "updates are pending" reminder.

## How the channel is chosen

For an alert carrying `topic: infra`, the first match wins:

1. an explicit route in `ROUTES` (`"infra": "my-channel"`),
2. a channel named like the template (`CHANNEL_TEMPLATE`, default `{topic}`, so `#infra`),
3. the `default` route (`"default": "general"`),
4. otherwise the alert is dropped and a warning is logged.

Channels are matched by name, ignoring case and accents. Ids are accepted too but never required.

## Quick start

### 1. Create the Discord bot

1. https://discord.com/developers/applications → **New Application** → **Bot** → **Reset Token** (shown once, keep it secret).
2. Invite it with `https://discord.com/oauth2/authorize?client_id=<APPLICATION_ID>&scope=bot&permissions=3072` (View Channels + Send Messages). The scope must be `bot`, otherwise the application is added without a bot user.
3. Create the text channels you want (`#infra`, `#backups`, ...) and make sure the bot can see and write in them.

### 2. Run the service

Requires Python 3.15 and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Boursyt/homelab-alerting-bots && cd homelab-alerting-bots
cp .env.example .env          # set DISCORD_TOKEN, never commit this file
uv run uvicorn --factory alerting_bots.main:create_app --port 8080
```

### 3. Send a test alert

```bash
curl -X POST localhost:8080/api/v2/alerts -H 'Content-Type: application/json' \
  -d '[{"labels":{"alertname":"Test","topic":"infra","severity":"warning"},"annotations":{"summary":"hello"}}]'
# {"sent":1,"skipped":0,"failed":0}
```

### Docker

```bash
docker build -f infra/docker/Dockerfile -t alerting-bots .
docker run --rm -p 8080:8080 --env-file .env alerting-bots
```

The image is non-root (uid 10001), listens on 8080 and answers `GET /healthz`. The CI publishes a multi-architecture image (`linux/amd64` and `linux/arm64`).

## Configuration

All settings are environment variables (a `.env` file is read too).

| Variable | Default | Meaning |
|---|---|---|
| `DISCORD_TOKEN` | required | bot token |
| `WEBHOOK_TOKEN` | empty | bearer token required on the endpoints; empty means no authentication |
| `ROUTES` | `{}` | JSON `{"<entrypoint>": {"<topic>": "<channel>", "default": "<channel>"}}`; the entrypoint for alerts is `alerts`; channels are names (or ids) |
| `CHANNEL_TEMPLATE` | `{topic}` | channel name used when a topic has no explicit route, e.g. `alertes-{topic}` |
| `ROUTE_LABEL` | `topic` | alert label that selects the topic |
| `DISCORD_GUILD` | empty | server id; empty means every server the bot is in is searched |
| `DATABASE_URL` | empty | PostgreSQL URL; when set, alert state is shared between instances (otherwise it lives in memory, single instance only) |
| `REPEAT_HOURS` | `12` | a firing alert is posted again as "STILL FIRING" after this delay |
| `WATCH`, `PENDING_MRS` | `[]` | see the section above |
| `RELEASES_CRON`, `REMINDER_CRON`, `REMINDER_EVERY_DAYS`, `TIMEZONE` | `0 9 * * *`, `0 10 * * 0`, `14`, `UTC` | scheduler timing |
| `IGNORE`, `TOPICS` | `[]` | see "Ignoring and re-labelling alerts" |
| `HIDDEN_LABELS` | `alertname, alertgroup, severity, topic, prometheus, prometheus_replica, endpoint` | JSON list of labels not shown as fields (severity is the color, the topic is the channel) |
| `DISCORD_API` | Discord API v10 | base URL, change only for tests |

Example: `ROUTES={"alerts":{"default":"general"}}` and `CHANNEL_TEMPLATE=alertes-{topic}` send `topic: backups` to `#alertes-backups` and anything else to `#general`.

## Connect your alerting

### vmalert

```bash
vmalert -notifier.url=http://alerting-bots:8080 -notifier.bearerToken=<WEBHOOK_TOKEN> ...
```

Put the topic in the rule labels:

```yaml
- alert: BackupStale
  expr: time() - kube_cronjob_status_last_successful_time > 93600
  labels: { topic: backups, severity: critical }
  annotations: { summary: "Backup {{ $labels.cronjob }} is stale" }
```

### Prometheus

```yaml
alerting:
  alertmanagers:
    - api_version: v2
      authorization: { credentials: <WEBHOOK_TOKEN> }
      static_configs: [{ targets: ["alerting-bots:8080"] }]
```

Prometheus then talks to the service directly: there is no grouping, silencing or inhibition, only routing.

## Ignoring and re-labelling alerts

Rules you do not own (for example the default kube-prometheus-stack ones) carry no `topic`. Two optional settings, both JSON lists of label matchers (regular expressions, full match):

```bash
IGNORE='[{"alertname":"Watchdog|InfoInhibitor"}]'
TOPICS='[{"match":{"alertname":"Node.*|Kubelet.*"},"topic":"infra"},{"match":{"namespace":"gitlab"},"topic":"apps"}]'
```

`IGNORE` drops matching alerts. `TOPICS` gives a topic to alerts that have no `topic` label (first match wins); an explicit label always wins.

## Deduplication

vmalert and Prometheus resend a firing alert at every evaluation. The service keeps one state per alert (hash of its labels):

- first firing: one message is posted;
- still firing: nothing, then a "STILL FIRING" message every `REPEAT_HOURS`;
- resolved: the original message is edited in place (green, "RESOLVED");
- firing again after a resolution: a new message.

With several instances set `DATABASE_URL` (the table is created at startup); a per-alert advisory lock prevents double posts.

## Releases and update reminder

A second process, `python -m alerting_bots.scheduler` (same image), runs two jobs:

- **Releases** (`RELEASES_CRON`, daily by default): posts a message when a watched project has a new release. The first run only records the current versions.
- **Reminder** (`REMINDER_CRON`, Sundays by default, at most every `REMINDER_EVERY_DAYS`): lists what is behind, and stays silent when everything is up to date.

Both post to the `releases` entrypoint (`ROUTES={"releases": {"default": "<channel>"}}`). State is stored in `DATABASE_URL`.

```bash
WATCH='[{"name":"k3s","latest":{"type":"k3s-channel","channel":"stable"},
         "current":{"type":"promql","url":"http://victoriametrics:8428","query":"kube_node_info","label":"kubelet_version"}}]'
PENDING_MRS='[{"name":"manual updates","url":"https://gitlab.example","project":"group/repo","branch_prefix":"renovate/manual-"}]'
```

| Source | Fields |
|---|---|
| `latest`: `github-release` | `repo` (`owner/name`) |
| `latest`: `k3s-channel` | `channel` (`stable`, `latest`...) |
| `current`: `promql` | `url`, `query`, `label` (the label holding the running version); basic auth with `PROMQL_USER` and `PROMQL_PASSWORD` |
| `PENDING_MRS` | open GitLab merge requests whose branch starts with `branch_prefix`; `GITLAB_TOKEN` (read_api) |

Run one job now: `uv run python -m alerting_bots.scheduler releases` or `... reminder`. Timezone of the crons: `TIMEZONE` (default `UTC`).

## Links in the message

Annotations that hold an `http(s)` URL become link buttons under the embed (up to 5):

| Annotation | Button |
|---|---|
| `dashboard` | Dashboard |
| `runbook` | Runbook |
| `logs` | Logs |
| `link_<name>` | the name, underscores as spaces |

vmalert and Prometheus template annotations, so the link can carry the right selector:

```yaml
annotations:
  dashboard: "https://grafana.example/d/node-exporter?var-instance={{ $labels.instance }}"
```

## Endpoints

| Method and path | Purpose |
|---|---|
| `POST /api/v2/alerts` | Alertmanager API v2 payload; answers `{"sent", "deduplicated", "ignored", "skipped", "failed"}` |
| `GET /healthz` | liveness |

An alert is shown as resolved when its `endsAt` is in the past. A 429 from Discord is retried after the delay it asks for; a failing channel counts as `failed` and never breaks the batch.

## Development

```bash
uv sync
uv run ruff check . && uv run ruff format --check .
uv run pytest
```

The tests never read `.env` and never call Discord.

The GitLab pipeline (`.gitlab-ci.yml` and `.gitlab/ci/`: ruff, pytest, image build with kaniko) only runs where the CI/CD variable `ENABLE_CI` is `true`, so mirrors do not run it.

## Layout

| Path | Content |
|---|---|
| `src/alerting_bots/` | the service |
| `tests/` | tests, no network |
| `infra/docker/` | Dockerfile of the image |
| `.gitlab/ci/` | CI jobs, included by `.gitlab-ci.yml` |
| `docs/` | assets |
| `pyproject.toml`, `uv.lock`, `.python-version` | project and pinned dependencies |

## License

MIT
