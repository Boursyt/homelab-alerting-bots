import logging
from datetime import UTC, datetime, timedelta

import httpx

from .config import Settings
from .discord import DiscordError
from .sources import fetch_current, fetch_latest, fetch_open_mrs, normalize

log = logging.getLogger("alerting_bots.jobs")
BLUE = 0x5865F2
ENTRYPOINT = "releases"


async def _channel(settings: Settings, discord) -> str | None:
    for ref in settings.candidates(ENTRYPOINT, ENTRYPOINT):
        channel = await discord.resolve(ref)
        if channel:
            return channel
    log.warning("no channel for the %s entrypoint", ENTRYPOINT)
    return None


async def check_releases(settings: Settings, discord, store, http: httpx.AsyncClient) -> int:
    channel = await _channel(settings, discord)
    posted = 0
    for watch in settings.watch:
        try:
            latest = await fetch_latest(watch.latest, http)
        except (httpx.HTTPError, ValueError, KeyError) as error:
            log.error("latest version of %s: %s", watch.name, error)
            continue
        key = f"release:{watch.name}"
        seen = await store.get_kv(key)
        if seen == latest.version:
            continue
        await store.set_kv(key, latest.version)
        if seen is None or channel is None:
            continue
        embed = {
            "title": f"New release: {watch.name} {latest.version}",
            "url": latest.url,
            "color": BLUE,
            "description": f"Previous: {seen}",
        }
        try:
            await discord.post_embed(channel, embed)
            posted += 1
        except DiscordError as error:
            log.error("%s", error)
    return posted


async def send_reminder(
    settings: Settings, discord, store, http: httpx.AsyncClient, now: datetime | None = None
) -> bool:
    now = now or datetime.now(UTC)
    last = await store.get_kv("reminder:last")
    if last and now - datetime.fromisoformat(last) < timedelta(
        days=settings.reminder_every_days - 1
    ):
        return False
    auth = (settings.promql_user, settings.promql_password or "") if settings.promql_user else None
    lines: list[str] = []
    for watch in settings.watch:
        if watch.current is None:
            continue
        try:
            latest = await fetch_latest(watch.latest, http)
            current = await fetch_current(watch.current, http, auth)
        except (httpx.HTTPError, ValueError, KeyError) as error:
            log.error("version check of %s: %s", watch.name, error)
            continue
        behind = sorted(v for v in current if normalize(v) != normalize(latest.version))
        if behind:
            lines.append(f"**{watch.name}**: {', '.join(behind)} → {latest.version}")
    for spec in settings.pending_mrs:
        try:
            mrs = await fetch_open_mrs(spec, settings.gitlab_token, http)
        except (httpx.HTTPError, KeyError) as error:
            log.error("open MRs of %s: %s", spec.get("name"), error)
            continue
        if mrs:
            titles = "\n".join(f"- [{mr['title']}]({mr['web_url']})" for mr in mrs[:10])
            lines.append(f"**{spec.get('name', 'merge requests')}**: {len(mrs)} open\n{titles}")
    if not lines:
        return False
    channel = await _channel(settings, discord)
    if channel is None:
        return False
    embed = {"title": "Updates are pending", "color": BLUE, "description": "\n".join(lines)[:4000]}
    await discord.post_embed(channel, embed)
    await store.set_kv("reminder:last", now.isoformat())
    return True
