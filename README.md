# homelab-alerting-bots

Generic bots that route homelab events to Discord.

- **Alerts**: an Alertmanager-compatible webhook (`POST /api/v2/alerts`, works with vmalert and Prometheus) posts each alert to the channel mapped to its `topic` label.
- **Releases** (planned): notifies when a new release of a watched project is out.
- **Reminders** (planned): a recurring reminder when updates are pending.

Everything is configured through environment variables, nothing is hard-coded: one Discord bot token, and a routing table `entrypoint -> topic -> channel id`.

Status: work in progress, see the plan in `docs/PLAN.md`.

License: MIT.
