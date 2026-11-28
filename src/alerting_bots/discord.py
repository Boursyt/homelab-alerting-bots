import asyncio
import time
import unicodedata

import httpx


class DiscordError(Exception):
    pass


def normalize(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return plain.lower().lstrip("#").strip()


class DiscordClient:
    def __init__(
        self,
        token: str,
        api: str,
        guild: str | None = None,
        http: httpx.AsyncClient | None = None,
    ):
        self._http = http or httpx.AsyncClient(timeout=10)
        self._api = api.rstrip("/")
        self._guild = guild
        self._headers = {"Authorization": f"Bot {token}"}
        self._channels: dict[str, str] = {}
        self._loaded_at = 0.0

    async def _get(self, path: str):
        response = await self._http.get(f"{self._api}{path}", headers=self._headers)
        if not response.is_success:
            raise DiscordError(f"Discord answered {response.status_code} for {path}")
        return response.json()

    async def _refresh(self) -> None:
        guilds = (
            [self._guild]
            if self._guild
            else [g["id"] for g in await self._get("/users/@me/guilds")]
        )
        channels: dict[str, str] = {}
        for guild in guilds:
            for channel in await self._get(f"/guilds/{guild}/channels"):
                if channel["type"] == 0:
                    channels.setdefault(normalize(channel["name"]), channel["id"])
        self._channels = channels
        self._loaded_at = time.monotonic()

    async def resolve(self, ref: str) -> str | None:
        if ref.isdigit():
            return ref
        key = normalize(ref)
        if key not in self._channels and time.monotonic() - self._loaded_at > 60:
            await self._refresh()
        return self._channels.get(key)

    async def post_embed(
        self, channel_id: str, embed: dict, components: list[dict] | None = None, retries: int = 3
    ) -> str:
        url = f"{self._api}/channels/{channel_id}/messages"
        for _ in range(retries):
            body = {"embeds": [embed], "components": components or []}
            response = await self._http.post(url, headers=self._headers, json=body)
            if response.status_code == 429:
                await asyncio.sleep(float(response.json().get("retry_after", 1)))
                continue
            if response.is_success:
                return response.json()["id"]
            detail = response.text[:300]
            raise DiscordError(
                f"Discord answered {response.status_code} for channel {channel_id}: {detail}"
            )
        raise DiscordError(f"Discord rate limit not cleared after {retries} tries")

    async def edit_embed(
        self, channel_id: str, message_id: str, embed: dict, components: list[dict] | None = None
    ) -> bool:
        url = f"{self._api}/channels/{channel_id}/messages/{message_id}"
        body = {"embeds": [embed], "components": components or []}
        response = await self._http.patch(url, headers=self._headers, json=body)
        if response.status_code == 404:
            return False
        if not response.is_success:
            detail = response.text[:300]
            raise DiscordError(
                f"Discord answered {response.status_code} editing {message_id}: {detail}"
            )
        return True

    async def aclose(self) -> None:
        await self._http.aclose()
