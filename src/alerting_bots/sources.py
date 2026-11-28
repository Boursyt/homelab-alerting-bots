from dataclasses import dataclass
from urllib.parse import quote

import httpx


@dataclass
class Release:
    version: str
    url: str


def normalize(version: str) -> str:
    return version.strip().removeprefix("v")


async def fetch_latest(spec: dict, http: httpx.AsyncClient) -> Release:
    kind = spec["type"]
    if kind == "github-release":
        repo = spec["repo"]
        response = await http.get(f"https://api.github.com/repos/{repo}/releases/latest")
        response.raise_for_status()
        data = response.json()
        return Release(data["tag_name"], data["html_url"])
    if kind == "k3s-channel":
        response = await http.get("https://update.k3s.io/v1-release/channels")
        response.raise_for_status()
        for channel in response.json()["data"]:
            if channel["name"] == spec.get("channel", "stable"):
                version = channel["latest"]
                return Release(version, f"https://github.com/k3s-io/k3s/releases/tag/{version}")
        raise ValueError(f"unknown k3s channel {spec.get('channel')}")
    raise ValueError(f"unknown latest source {kind}")


async def fetch_current(
    spec: dict, http: httpx.AsyncClient, auth: tuple[str, str] | None = None
) -> set[str]:
    if spec["type"] != "promql":
        raise ValueError(f"unknown current source {spec['type']}")
    response = await http.get(
        spec["url"].rstrip("/") + "/api/v1/query", params={"query": spec["query"]}, auth=auth
    )
    response.raise_for_status()
    label = spec["label"]
    return {r["metric"][label] for r in response.json()["data"]["result"] if label in r["metric"]}


async def fetch_open_mrs(spec: dict, token: str | None, http: httpx.AsyncClient) -> list[dict]:
    project = quote(spec["project"], safe="")
    response = await http.get(
        f"{spec['url'].rstrip('/')}/api/v4/projects/{project}/merge_requests",
        params={"state": "opened", "per_page": 100},
        headers={"PRIVATE-TOKEN": token} if token else {},
    )
    response.raise_for_status()
    prefix = spec.get("branch_prefix", "")
    return [mr for mr in response.json() if mr["source_branch"].startswith(prefix)]
