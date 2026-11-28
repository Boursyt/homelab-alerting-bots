# homelab-alerting-bots

Generic bots that route homelab events to Discord.

- **Alerts**: an Alertmanager-compatible webhook (`POST /api/v2/alerts`, works with vmalert and Prometheus) posts each alert to the channel mapped to its `topic` label.
- **Releases** (planned): notifies when a new release of a watched project is out.
- **Reminders** (planned): a recurring reminder when updates are pending.

Everything is configured through environment variables, nothing is hard-coded: one Discord bot token, and a routing table `entrypoint -> topic -> channel id`.

Status: work in progress, see the plan in `docs/PLAN.md`.

License: MIT.

## Run

```bash
cp .env.example .env     # fill DISCORD_TOKEN (never commit .env)
uv run uvicorn --factory alerting_bots.main:create_app --port 8080
curl -X POST localhost:8080/api/v2/alerts -H 'Content-Type: application/json' \
  -d '[{"labels":{"alertname":"Test","topic":"infra","severity":"warning"},"annotations":{"summary":"hello"}}]'
```

## Configuration

| Variable | Meaning |
|---|---|
| `DISCORD_TOKEN` | bot token |
| `WEBHOOK_TOKEN` | optional bearer token required on the endpoints (empty = no authentication) |
| `CHANNEL_TEMPLATE` | channel name for a topic, default `{topic}`: just create a channel named like your topic (override, e.g. `alertes-{topic}`) |
| `ROUTES` | JSON `{"<entrypoint>": {"<topic>": "<channel name or id>", "default": "<channel name or id>"}}`; names, not ids; explicit routes win over the template, `default` is the fallback channel |
| `DISCORD_GUILD` | optional server id, otherwise every server the bot is in is searched |
| `ROUTE_LABEL` | alert label that selects the topic (default `topic`) |
