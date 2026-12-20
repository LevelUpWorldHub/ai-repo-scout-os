from __future__ import annotations

import base64
import json
from typing import Any

import pytest

from ai_repo_scout.discovery import (
    CLUSTER_QUERIES,
    DiscoveryEngine,
    GitHubClient,
    GitHubError,
    HttpResponse,
    extract_repos_from_markdown,
    is_ai_relevant,
    is_list_repo,
    resolve_token,
)
from ai_repo_scout.models import RepoCandidate
from ai_repo_scout.ranking import CLUSTERS
from ai_repo_scout.sources.multi_platform import normalize_finds
from conftest import make_candidate


def _repo(full_name: str, stars: int = 5000, desc: str = "llm", topics: list[str] | None = None) -> dict[str, Any]:
    return {
        "full_name": full_name,
        "html_url": f"https://github.com/{full_name}",
        "description": desc,
        "stargazers_count": stars,
        "forks_count": stars // 10,
        "pushed_at": "2026-12-10T00:00:00Z",
        "license": {"spdx_id": "MIT"},
        "topics": topics or [],
        "language": "Python",
        "archived": False,
    }


class FakeTransport:
    def __init__(self, routes: dict[str, tuple[int, dict[str, str], Any]] | None = None) -> None:
        self.routes = routes or {}
        self.calls: list[tuple[str, dict[str, str]]] = []

    def get(self, url: str, headers: dict[str, str]) -> HttpResponse:
        self.calls.append((url, headers))
        for key, (status, hdrs, body) in self.routes.items():
            if key in url:
                return HttpResponse(status, hdrs, json.dumps(body).encode())
        if "/search/repositories" in url:
            return HttpResponse(200, {}, json.dumps({"items": [_repo("acme/llm-tool")]}).encode())
        if url.endswith("/readme"):
            content = base64.b64encode(b"[x](https://github.com/acme/vision-lib)").decode()
            return HttpResponse(200, {}, json.dumps({"encoding": "base64", "content": content}).encode())
        if "/commits" in url:
            return HttpResponse(
                200,
                {"link": '<x?page=42>; rel="last"'},
                json.dumps([{"sha": "abc", "commit": {"committer": {"date": "2026-12-11T00:00:00Z"}}}]).encode(),
            )
        if "/repos/" in url:
            name = url.split("/repos/")[1].split("/")[0:2]
            return HttpResponse(200, {}, json.dumps(_repo("/".join(name), desc="computer vision image")).encode())
        return HttpResponse(404, {}, b"{}")


def test_cluster_queries_cover_all_clusters() -> None:
    assert set(CLUSTER_QUERIES) == set(CLUSTERS)


def test_token_resolution_prefers_gh_token() -> None:
    assert resolve_token({"GH_TOKEN": "a", "GITHUB_TOKEN": "b"}) == "a"
    assert resolve_token({"GITHUB_TOKEN": "b"}) == "b"
    assert resolve_token({}) is None


def test_auth_header_sent_only_when_token_present() -> None:
    t = FakeTransport()
    GitHubClient(token="secret", transport=t).get_repo("a/b")
    assert t.calls[0][1]["Authorization"] == "Bearer secret"
    t2 = FakeTransport()
    GitHubClient(token=None, transport=t2).get_repo("a/b")
    assert "Authorization" not in t2.calls[0][1]


def test_invalid_token_falls_back_to_unauthenticated() -> None:
    class Once401(FakeTransport):
        def get(self, url: str, headers: dict[str, str]) -> HttpResponse:
            if "Authorization" in headers:
                self.calls.append((url, headers))
                return HttpResponse(401, {}, b"{}")
            return super().get(url, headers)

    client = GitHubClient(token="bad", transport=Once401(), sleep=lambda _s: None)
    data = client.get_repo("a/b")
    assert data["full_name"] == "a/b"
    assert client.authenticated is False


def test_rate_limit_does_not_drop_valid_token() -> None:
    class Limited(FakeTransport):
        n = 0

        def get(self, url: str, headers: dict[str, str]) -> HttpResponse:
            self.n += 1
            if self.n == 1:
                return HttpResponse(403, {"retry-after": "1"}, b"{}")
            return super().get(url, headers)

    client = GitHubClient(token="good", transport=Limited(), sleep=lambda _s: None)
    client.get_repo("a/b")
    assert client.authenticated is True


def test_commit_count_from_link_header() -> None:
    from datetime import UTC, datetime

    client = GitHubClient(transport=FakeTransport())
    assert client.commit_count_since("a/b", datetime(2026, 11, 1, tzinfo=UTC)) == 42
    assert client.latest_commit("a/b") == ("2026-12-11T00:00:00Z", "abc")


def test_error_raises() -> None:
    client = GitHubClient(transport=FakeTransport({"oops": (500, {}, {})}), max_retries=0, sleep=lambda _s: None)
    with pytest.raises(GitHubError):
        client.get("/oops")


def test_readme_extraction() -> None:
    text = "see https://github.com/a/b and https://github.com/topics/llm and https://github.com/a/b"
    assert extract_repos_from_markdown(text) == ["a/b"]


def test_engine_runs_all_channels_and_merges_platform_finds() -> None:
    client = GitHubClient(transport=FakeTransport())
    engine = DiscoveryEngine(client, enrich_limit=5)
    finds = normalize_finds([{"platform": "Perplexity", "url": "https://github.com/per/agent-kit"}])
    result = engine.run(platform_finds=finds)
    names = {c.full_name for c in result.candidates}
    assert "acme/llm-tool" in names
    assert "per/agent-kit" in names
    per = next(c for c in result.candidates if c.full_name == "per/agent-kit")
    assert per.source_platform == "perplexity"
    assert per.commits_30d == 42
    assert result.errors == []


def test_filters() -> None:
    assert is_list_repo(make_candidate("sindresorhus/awesome"))
    assert is_list_repo(make_candidate("x/awesome-llm"))
    assert not is_list_repo(make_candidate("x/llm"))
    assert is_ai_relevant(make_candidate("x/y", description="A coding agent"))
    assert not is_ai_relevant(
        RepoCandidate(full_name="x/recipes", source_url="https://github.com/x/recipes", description="cooking")
    )
