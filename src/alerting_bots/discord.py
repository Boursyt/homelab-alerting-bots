import asyncio

import httpx


class DiscordError(Exception):
    pass


class DiscordClient:
    def __init__(self, token: str, api: str, http: httpx.AsyncClient | None = None):
        self._http = http or httpx.AsyncClient(timeout=10)
        self._api = api.rstrip("/")
        self._headers = {"Authorization": f"Bot {token}"}

    async def post_embed(self, channel_id: str, embed: dict, retries: int = 3) -> None:
        url = f"{self._api}/channels/{channel_id}/messages"
        for _ in range(retries):
            response = await self._http.post(url, headers=self._headers, json={"embeds": [embed]})
            if response.status_code == 429:
                await asyncio.sleep(float(response.json().get("retry_after", 1)))
                continue
            if response.is_success:
                return
            raise DiscordError(f"Discord answered {response.status_code} for channel {channel_id}")
        raise DiscordError(f"Discord rate limit not cleared after {retries} tries")

    async def aclose(self) -> None:
        await self._http.aclose()
