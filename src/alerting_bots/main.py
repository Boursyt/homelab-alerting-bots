import hmac
import logging
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import Depends, FastAPI, Header, HTTPException

from .alerts import Alert
from .config import Settings
from .discord import DiscordClient, DiscordError
from .dispatch import dispatch
from .store import MemoryStore, PostgresStore

log = logging.getLogger("alerting_bots")


def create_app(
    settings: Settings | None = None, discord: DiscordClient | None = None, store=None
) -> FastAPI:
    settings = settings or Settings()
    discord = discord or DiscordClient(
        settings.discord_token, settings.discord_api, settings.discord_guild
    )
    if store is None:
        store = PostgresStore(settings.database_url) if settings.database_url else MemoryStore()
    repeat = timedelta(hours=settings.repeat_hours)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await store.setup()
        yield
        await store.close()

    app = FastAPI(title="alerting-bots", lifespan=lifespan)

    def authorize(authorization: str | None = Header(default=None)) -> None:
        if not settings.webhook_token:
            return
        expected = f"Bearer {settings.webhook_token}"
        if authorization is None or not hmac.compare_digest(authorization, expected):
            raise HTTPException(status_code=401, detail="unauthorized")

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"status": "ok"}

    @app.post("/api/v2/alerts", dependencies=[Depends(authorize)])
    async def alerts(batch: list[Alert]) -> dict:
        sent = skipped = deduplicated = failed = ignored = 0
        for alert in batch:
            if settings.is_ignored(alert.labels):
                ignored += 1
                continue
            channel = None
            try:
                for ref in settings.candidates("alerts", settings.topic_of(alert.labels)):
                    channel = await discord.resolve(ref)
                    if channel:
                        break
                if channel is None:
                    log.warning("no route for alert %s", alert.labels.get("alertname"))
                    skipped += 1
                    continue
                action = await dispatch(
                    alert, channel, discord, store, repeat, hidden=settings.hidden_labels
                )
            except DiscordError as error:
                log.error("%s", error)
                failed += 1
                continue
            if action == "deduplicated":
                deduplicated += 1
            else:
                sent += 1
        return {
            "sent": sent,
            "deduplicated": deduplicated,
            "ignored": ignored,
            "skipped": skipped,
            "failed": failed,
        }

    return app
