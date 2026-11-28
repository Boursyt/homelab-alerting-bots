from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from alerting_bots.alerts import Alert
from alerting_bots.config import Settings
from alerting_bots.discord import DiscordError
from alerting_bots.dispatch import dispatch
from alerting_bots.main import create_app
from alerting_bots.store import MemoryStore


class FakeDiscord:
    def __init__(self, fail: bool = False):
        self.posts: list[tuple[str, dict]] = []
        self.fail = fail
        self.names = {"alertes-apps": "333", "apps": "444", "general": "999"}

    async def resolve(self, ref: str) -> str | None:
        return ref if ref.isdigit() else self.names.get(ref)

    async def post_embed(self, channel_id: str, embed: dict, components=None) -> None:
        if self.fail:
            raise DiscordError("boom")
        self.posts.append((channel_id, embed))
        self.components = components
        return str(len(self.posts))

    async def edit_embed(self, channel_id, message_id, embed, components=None) -> bool:
        self.edits = getattr(self, "edits", [])
        self.edits.append((channel_id, message_id, embed))
        return True


def make(routes=None, webhook_token=None, fail=False, template=None, **extra):
    settings = Settings(
        _env_file=None,
        discord_token="x",
        webhook_token=webhook_token,
        **({"channel_template": template} if template else {}),
        **extra,
        routes=routes or {"alerts": {"infra": "111", "default": "999"}},
    )
    fake = FakeDiscord(fail)
    return TestClient(create_app(settings, fake)), fake


def alert(**labels):
    return {"labels": {"alertname": "A", **labels}, "annotations": {"summary": "s"}}


def test_routes_by_topic():
    client, fake = make()
    response = client.post("/api/v2/alerts", json=[alert(topic="infra")])
    assert response.json() == {
        "sent": 1,
        "deduplicated": 0,
        "ignored": 0,
        "skipped": 0,
        "failed": 0,
    }
    assert fake.posts[0][0] == "111"


def test_unknown_topic_goes_to_default():
    client, fake = make()
    client.post("/api/v2/alerts", json=[alert(topic="nope")])
    assert fake.posts[0][0] == "999"


def test_default_template_uses_the_topic_as_channel_name():
    client, fake = make(routes={"alerts": {"default": "general"}})
    client.post("/api/v2/alerts", json=[alert(topic="apps")])
    assert fake.posts[0][0] == "444"


def test_explicit_route_beats_the_template():
    client, fake = make(routes={"alerts": {"apps": "alertes-apps", "default": "general"}})
    client.post("/api/v2/alerts", json=[alert(topic="apps")])
    assert fake.posts[0][0] == "333"


def test_name_template_resolves_the_channel():
    client, fake = make(routes={"alerts": {"default": "general"}}, template="alertes-{topic}")
    client.post("/api/v2/alerts", json=[alert(topic="apps")])
    assert fake.posts[0][0] == "333"


def test_unresolvable_template_falls_back_to_default_name():
    client, fake = make(routes={"alerts": {"default": "general"}}, template="alertes-{topic}")
    client.post("/api/v2/alerts", json=[alert(topic="nope")])
    assert fake.posts[0][0] == "999"


def test_no_route_is_skipped():
    client, fake = make(routes={"alerts": {"infra": "111"}})
    response = client.post("/api/v2/alerts", json=[alert(topic="nope")])
    assert response.json()["skipped"] == 1
    assert fake.posts == []


def test_resolved_is_green_and_firing_critical_is_red():
    client, fake = make()
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    client.post("/api/v2/alerts", json=[{**alert(topic="infra"), "endsAt": past}])
    client.post("/api/v2/alerts", json=[alert(topic="infra", severity="critical")])
    assert fake.posts[0][1]["color"] == 0x3BA55D
    assert fake.posts[1][1]["color"] == 0xED4245


def test_bearer_token_is_enforced():
    client, fake = make(webhook_token="secret")
    assert client.post("/api/v2/alerts", json=[alert()]).status_code == 401
    ok = client.post("/api/v2/alerts", json=[alert()], headers={"Authorization": "Bearer secret"})
    assert ok.status_code == 200


def test_empty_bearer_token_disables_auth():
    client, _ = make(webhook_token="")
    assert client.post("/api/v2/alerts", json=[alert()]).status_code == 200


def test_dashboard_and_runbook_become_link_buttons():
    client, fake = make()
    payload = alert(topic="infra")
    payload["annotations"] |= {
        "dashboard": "https://grafana.example/d/abc?var-node=doru",
        "runbook": "https://wiki.example/r",
        "link_Open_issue": "https://git.example/1",
        "summary": "s",
    }
    client.post("/api/v2/alerts", json=[payload])
    buttons = fake.components[0]["components"]
    assert [b["label"] for b in buttons] == ["Dashboard", "Runbook", "Open issue"]
    assert buttons[0]["url"] == "https://grafana.example/d/abc?var-node=doru"


def test_non_http_links_are_ignored():
    client, fake = make()
    payload = alert(topic="infra")
    payload["annotations"]["dashboard"] = "javascript:alert(1)"
    client.post("/api/v2/alerts", json=[payload])
    assert fake.components == []


def test_same_firing_alert_is_posted_once():
    client, fake = make()
    for _ in range(3):
        response = client.post("/api/v2/alerts", json=[alert(topic="infra")])
    assert len(fake.posts) == 1
    assert response.json()["deduplicated"] == 1


def test_resolution_edits_the_original_message_once():
    client, fake = make()
    client.post("/api/v2/alerts", json=[alert(topic="infra")])
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    resolved = {**alert(topic="infra"), "endsAt": past}
    client.post("/api/v2/alerts", json=[resolved])
    client.post("/api/v2/alerts", json=[resolved])
    assert len(fake.posts) == 1
    assert len(fake.edits) == 1
    assert fake.edits[0][1] == "1"
    assert fake.edits[0][2]["color"] == 0x3BA55D


def test_firing_again_after_resolution_posts_a_new_message():
    client, fake = make()
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    client.post("/api/v2/alerts", json=[alert(topic="infra")])
    client.post("/api/v2/alerts", json=[{**alert(topic="infra"), "endsAt": past}])
    client.post("/api/v2/alerts", json=[alert(topic="infra")])
    assert len(fake.posts) == 2


async def test_repeat_after_the_interval():
    store = MemoryStore()
    fake = FakeDiscord()
    first = datetime.now(UTC)
    one = Alert(labels={"alertname": "A", "topic": "infra"})
    repeat = timedelta(hours=12)
    assert await dispatch(one, "1", fake, store, repeat, first) == "posted"
    assert (
        await dispatch(one, "1", fake, store, repeat, first + timedelta(hours=1)) == "deduplicated"
    )
    assert await dispatch(one, "1", fake, store, repeat, first + timedelta(hours=13)) == "repeated"
    assert fake.posts[1][1]["title"].startswith("STILL FIRING")


def test_discord_failure_is_counted_not_raised():
    client, _ = make(fail=True)
    response = client.post("/api/v2/alerts", json=[alert(topic="infra")])
    assert response.status_code == 200
    assert response.json()["failed"] == 1


@pytest.mark.parametrize("path", ["/healthz"])
def test_health(path):
    client, _ = make()
    assert client.get(path).json() == {"status": "ok"}


def test_ignored_alerts_are_dropped():
    client, fake = make(ignore=[{"alertname": "Watchdog|InfoInhibitor"}])
    response = client.post("/api/v2/alerts", json=[alert(alertname="Watchdog")])
    assert response.json()["ignored"] == 1
    assert fake.posts == []


def test_topic_rules_route_alerts_without_a_topic_label():
    client, fake = make(topics=[{"match": {"alertname": "Node.*"}, "topic": "apps"}])
    client.post("/api/v2/alerts", json=[alert(alertname="NodeFilesystemFull")])
    assert fake.posts[0][0] == "444"


def test_topic_label_wins_over_topic_rules():
    client, fake = make(topics=[{"match": {"alertname": ".*"}, "topic": "apps"}])
    client.post("/api/v2/alerts", json=[alert(alertname="X", topic="infra")])
    assert fake.posts[0][0] == "111"


def test_internal_generator_url_is_not_used_as_embed_url():
    client, fake = make()
    internal = {
        **alert(topic="infra"),
        "generatorURL": "http://vmalert-pod:8080/vmalert/alert?id=1",
    }
    public = {**alert(topic="infra", alertname="B"), "generatorURL": "https://vm.example.com/x"}
    client.post("/api/v2/alerts", json=[internal, public])
    assert "url" not in fake.posts[0][1]
    assert fake.posts[1][1]["url"] == "https://vm.example.com/x"


def test_noisy_labels_are_hidden_and_description_wins():
    client, fake = make()
    payload = alert(topic="infra", prometheus="monitoring/kps", instance="doru")
    payload["annotations"] = {"summary": "generic", "description": "specific text"}
    client.post("/api/v2/alerts", json=[payload])
    embed = fake.posts[0][1]
    assert [f["name"] for f in embed["fields"]] == ["instance"]
    assert embed["description"] == "specific text"
