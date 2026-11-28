from datetime import UTC, datetime, timedelta

import httpx

from alerting_bots.config import Settings
from alerting_bots.jobs import check_releases, send_reminder
from alerting_bots.store import MemoryStore


class FakeDiscord:
    def __init__(self):
        self.posts = []

    async def resolve(self, ref):
        return "1" if ref == "releases" else None

    async def post_embed(self, channel_id, embed, components=None):
        self.posts.append(embed)
        return str(len(self.posts))


def settings(**extra):
    return Settings(
        _env_file=None,
        discord_token="x",
        routes={"releases": {"default": "releases"}},
        watch=[
            {
                "name": "k3s",
                "latest": {"type": "k3s-channel", "channel": "stable"},
                "current": {
                    "type": "promql",
                    "url": "http://vm",
                    "query": "kube_node_info",
                    "label": "kubelet_version",
                },
            }
        ],
        **extra,
    )


def http_client(latest="v1.37.3+k3s1", current=("v1.37.2+k3s1",), mrs=()):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "update.k3s.io" in url:
            return httpx.Response(200, json={"data": [{"name": "stable", "latest": latest}]})
        if "/api/v1/query" in url:
            result = [{"metric": {"kubelet_version": v}} for v in current]
            return httpx.Response(200, json={"data": {"result": result}})
        if "merge_requests" in url:
            return httpx.Response(200, json=list(mrs))
        return httpx.Response(404)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_first_run_only_records_the_baseline():
    store, discord = MemoryStore(), FakeDiscord()
    assert await check_releases(settings(), discord, store, http_client()) == 0
    assert await store.get_kv("release:k3s") == "v1.37.3+k3s1"
    assert discord.posts == []


async def test_new_release_is_posted_once():
    store, discord = MemoryStore(), FakeDiscord()
    await store.set_kv("release:k3s", "v1.37.2+k3s1")
    assert await check_releases(settings(), discord, store, http_client()) == 1
    assert "v1.37.3+k3s1" in discord.posts[0]["title"]
    assert await check_releases(settings(), discord, store, http_client()) == 0


async def test_reminder_lists_what_is_behind_then_waits():
    store, discord = MemoryStore(), FakeDiscord()
    now = datetime.now(UTC)
    assert await send_reminder(settings(), discord, store, http_client(), now) is True
    assert "v1.37.2+k3s1" in discord.posts[0]["description"]
    assert (
        await send_reminder(settings(), discord, store, http_client(), now + timedelta(days=7))
        is False
    )
    assert (
        await send_reminder(settings(), discord, store, http_client(), now + timedelta(days=14))
        is True
    )


async def test_reminder_is_silent_when_up_to_date():
    store, discord = MemoryStore(), FakeDiscord()
    client = http_client(latest="v1.37.2+k3s1")
    assert await send_reminder(settings(), discord, store, client) is False
    assert discord.posts == []


async def test_reminder_lists_open_merge_requests():
    store, discord = MemoryStore(), FakeDiscord()
    mr = {"title": "Update x", "web_url": "https://git/mr/1", "source_branch": "renovate/manual-x"}
    cfg = settings(
        pending_mrs=[
            {
                "name": "manual updates",
                "url": "https://git",
                "project": "a/b",
                "branch_prefix": "renovate/manual-",
            }
        ]
    )
    client = http_client(latest="v1.37.2+k3s1", mrs=[mr])
    assert await send_reminder(cfg, discord, store, client) is True
    assert "Update x" in discord.posts[0]["description"]
