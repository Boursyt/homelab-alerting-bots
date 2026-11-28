from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    discord_token: str
    webhook_token: str | None = None
    discord_api: str = "https://discord.com/api/v10"
    discord_guild: str | None = None
    route_label: str = "topic"
    channel_template: str = "{topic}"
    database_url: str | None = None
    repeat_hours: float = 12
    routes: dict[str, dict[str, str]] = {}

    def candidates(self, entrypoint: str, topic: str | None) -> list[str]:
        table = self.routes.get(entrypoint, {})
        refs = []
        if topic and topic in table:
            refs.append(table[topic])
        if topic:
            refs.append(self.channel_template.format(topic=topic))
        if "default" in table:
            refs.append(table["default"])
        return refs
