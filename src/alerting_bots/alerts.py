import hashlib
from datetime import UTC, datetime
from urllib.parse import urlparse

from pydantic import BaseModel

RED = 0xED4245
GREEN = 0x3BA55D
ORANGE = 0xFAA61A


class Alert(BaseModel):
    labels: dict[str, str] = {}
    annotations: dict[str, str] = {}
    startsAt: datetime | None = None
    endsAt: datetime | None = None
    generatorURL: str | None = None

    def fingerprint(self) -> str:
        raw = "\xff".join(f"{k}={v}" for k, v in sorted(self.labels.items()))
        return hashlib.sha256(raw.encode()).hexdigest()

    def is_resolved(self, now: datetime | None = None) -> bool:
        now = now or datetime.now(UTC)
        return self.endsAt is not None and self.endsAt.year > 1 and self.endsAt <= now


LINK_KEYS = {"dashboard": "Dashboard", "runbook": "Runbook", "logs": "Logs"}


def build_links(alert: Alert) -> list[dict]:
    buttons = []
    for key, value in alert.annotations.items():
        if key in LINK_KEYS:
            label = LINK_KEYS[key]
        elif key.startswith("link_"):
            label = key.removeprefix("link_").replace("_", " ").capitalize()
        else:
            continue
        if value.startswith(("http://", "https://")):
            buttons.append({"type": 2, "style": 5, "label": label[:80], "url": value})
    buttons = buttons[:5]
    return [{"type": 1, "components": buttons}] if buttons else []


def build_embed(
    alert: Alert,
    hidden_labels: tuple[str, ...] | list[str] = ("alertname",),
    label: str | None = None,
) -> dict:
    resolved = alert.is_resolved()
    label = label or ("RESOLVED" if resolved else "FIRING")
    name = alert.labels.get("alertname", "alert")
    severity = alert.labels.get("severity")
    color = GREEN if resolved else RED if severity == "critical" else ORANGE
    summary = alert.annotations.get("description") or alert.annotations.get("summary") or ""
    embed: dict = {
        "title": f"{label}: {name}"[:256],
        "description": summary[:4096],
        "color": color,
        "fields": [
            {"name": key, "value": value[:1024] or "-", "inline": True}
            for key, value in sorted(alert.labels.items())
            if key not in hidden_labels
        ][:25],
    }
    if alert.generatorURL and "." in (urlparse(alert.generatorURL).hostname or ""):
        embed["url"] = alert.generatorURL
    if alert.startsAt:
        embed["timestamp"] = alert.startsAt.isoformat()
    return embed
