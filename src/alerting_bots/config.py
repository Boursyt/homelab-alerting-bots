from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    discord_token: str
    webhook_token: str | None = None
    discord_api: str = "https://discord.com/api/v10"
    route_label: str = "topic"
    routes: dict[str, dict[str, str]] = {}

    def channel_for(self, entrypoint: str, topic: str | None) -> str | None:
        table = self.routes.get(entrypoint, {})
        return table.get(topic or "", table.get("default"))
