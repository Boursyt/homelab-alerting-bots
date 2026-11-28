import hmac
import logging

from fastapi import Depends, FastAPI, Header, HTTPException

from .alerts import Alert, build_embed, build_links
from .config import Settings
from .discord import DiscordClient, DiscordError

log = logging.getLogger("alerting_bots")


def create_app(settings: Settings | None = None, discord: DiscordClient | None = None) -> FastAPI:
    settings = settings or Settings()
    discord = discord or DiscordClient(
        settings.discord_token, settings.discord_api, settings.discord_guild
    )
    app = FastAPI(title="alerting-bots")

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
        sent = skipped = failed = 0
        for alert in batch:
            channel = None
            try:
                for ref in settings.candidates("alerts", alert.labels.get(settings.route_label)):
                    channel = await discord.resolve(ref)
                    if channel:
                        break
            except DiscordError as error:
                log.error("%s", error)
            if channel is None:
                log.warning("no route for alert %s", alert.labels.get("alertname"))
                skipped += 1
                continue
            try:
                await discord.post_embed(channel, build_embed(alert), build_links(alert))
                sent += 1
            except DiscordError as error:
                log.error("%s", error)
                failed += 1
        return {"sent": sent, "skipped": skipped, "failed": failed}

    return app
