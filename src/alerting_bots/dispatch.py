from datetime import UTC, datetime, timedelta

from .alerts import Alert, build_embed, build_links
from .store import AlertState


async def dispatch(
    alert: Alert,
    channel_id: str,
    discord,
    store,
    repeat: timedelta,
    now: datetime | None = None,
    hidden: tuple[str, ...] | list[str] = ("alertname",),
) -> str:
    now = now or datetime.now(UTC)
    fingerprint = alert.fingerprint()
    links = build_links(alert)
    async with store.session(fingerprint) as session:
        state = await session.get()
        if alert.is_resolved(now):
            if state is not None and state.status == "resolved":
                return "deduplicated"
            embed = build_embed(alert, hidden)
            if state is not None:
                edited = await discord.edit_embed(state.channel_id, state.message_id, embed, links)
                message_id, channel = (state.message_id, state.channel_id)
                if not edited:
                    message_id, channel = (
                        await discord.post_embed(channel_id, embed, links),
                        channel_id,
                    )
            else:
                message_id, channel = await discord.post_embed(channel_id, embed, links), channel_id
            await session.put(AlertState(fingerprint, channel, message_id, "resolved", now))
            return "resolved"
        if state is None or state.status == "resolved":
            message_id = await discord.post_embed(channel_id, build_embed(alert, hidden), links)
            await session.put(AlertState(fingerprint, channel_id, message_id, "firing", now))
            return "posted"
        if now - state.last_sent >= repeat:
            embed = build_embed(alert, hidden, label="STILL FIRING")
            message_id = await discord.post_embed(channel_id, embed, links)
            await session.put(AlertState(fingerprint, channel_id, message_id, "firing", now))
            return "repeated"
        return "deduplicated"
