import asyncio
import logging
import sys

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from .config import Settings
from .discord import DiscordClient
from .jobs import check_releases, send_reminder
from .store import MemoryStore, PostgresStore


async def run(once: str | None = None) -> None:
    logging.basicConfig(level=logging.INFO)
    settings = Settings()
    discord = DiscordClient(settings.discord_token, settings.discord_api, settings.discord_guild)
    store = PostgresStore(settings.database_url) if settings.database_url else MemoryStore()
    await store.setup()
    http = httpx.AsyncClient(timeout=20, headers={"User-Agent": "alerting-bots"})

    async def releases() -> None:
        await check_releases(settings, discord, store, http)

    async def reminder() -> None:
        await send_reminder(settings, discord, store, http)

    if once:
        await {"releases": releases, "reminder": reminder}[once]()
        return
    scheduler = AsyncIOScheduler(timezone=settings.timezone)
    scheduler.add_job(releases, CronTrigger.from_crontab(settings.releases_cron, settings.timezone))
    scheduler.add_job(reminder, CronTrigger.from_crontab(settings.reminder_cron, settings.timezone))
    scheduler.start()
    await asyncio.Event().wait()


def main() -> None:
    asyncio.run(run(sys.argv[1] if len(sys.argv) > 1 else None))


if __name__ == "__main__":
    main()
