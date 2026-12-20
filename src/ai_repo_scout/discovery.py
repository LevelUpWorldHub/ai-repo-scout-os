"""Live GitHub discovery engine.

Scans, per cluster, (1) most-starred AI/ML repositories, (2) recently active / trending
repositories and (3) curated awesome lists, then enriches candidates with commit velocity.
Uses ``GH_TOKEN`` / ``GITHUB_TOKEN`` when present and falls back to unauthenticated
requests gracefully. Standard library only.
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from ai_repo_scout.models import RepoCandidate
from ai_repo_scout.ranking import CLUSTERS
from ai_repo_scout.sources.multi_platform import PlatformFind, canonical_github_repo

API_ROOT = "https://api.github.com"
USER_AGENT = "ai-repo-scout-os/1.0 (+https://github.com/LevelUpWorldHub/ai-repo-scout-os)"

# Per-cluster GitHub search queries (topic/keyword based).
CLUSTER_QUERIES: dict[str, tuple[str, ...]] = {
    "ai_ml_fundamentals": (
        "topic:machine-learning",
        "topic:artificial-intelligence",
        "machine learning from scratch",
    ),
    "deep_learning_architectures": (
        "topic:deep-learning",
        "topic:neural-network",
        "deep learning framework",
    ),
    "reasoning_deep_thought": (
        "topic:reasoning llm",
        "chain-of-thought",
        "reasoning model test-time scaling",
    ),
    "llms_nlp": (
        "topic:llm",
        "topic:nlp",
        "large language model",
    ),
    "computer_vision": (
        "topic:computer-vision",
        "topic:vision-transformer",
        "topic:diffusion-models",
    ),
    "ai_agents_automation": (
        "topic:ai-agents",
        "topic:llm-agent",
        "browser automation agent",
        "coding agent",
    ),
}

CURATED_LISTS: dict[str, str] = {
    "josephmisiti/awesome-machine-learning": "ai_ml_fundamentals",
    "ChristosChristofidis/awesome-deep-learning": "deep_learning_architectures",
    "hankcs/awesome-llm": "llms_nlp",
    "Hannibal046/Awesome-LLM": "llms_nlp",
    "e2b-dev/awesome-ai-agents": "ai_agents_automation",
    "kyrolabs/awesome-agents": "ai_agents_automation",
    "jbhuang0604/awesome-computer-vision": "computer_vision",
    "atfortes/Awesome-LLM-Reasoning": "reasoning_deep_thought",
}

_README_REPO = re.compile(r"github\.com/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9._-]+)", re.IGNORECASE)


class GitHubError(RuntimeError):
    """Raised when the GitHub API cannot satisfy a request."""


@dataclass
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes


class Transport(Protocol):
    def get(self, url: str, headers: dict[str, str]) -> HttpResponse: ...


class UrllibTransport:
    """Default transport using urllib.request."""

    def __init__(self, timeout: float = 20.0) -> None:
        self.timeout = timeout

    def get(self, url: str, headers: dict[str, str]) -> HttpResponse:
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return HttpResponse(
                    status=int(response.status),
                    headers={k.lower(): v for k, v in response.headers.items()},
                    body=response.read(),
                )
        except urllib.error.HTTPError as exc:
            return HttpResponse(
                status=int(exc.code),
                headers={k.lower(): v for k, v in (exc.headers or {}).items()},
                body=exc.read() or b"",
            )
        except urllib.error.URLError as exc:
            raise GitHubError(f"network error for {url}: {exc.reason}") from exc
        except (http.client.HTTPException, OSError) as exc:
            # Dropped connections and timeouts surface as transient network errors.
            raise GitHubError(f"network error for {url}: {exc.__class__.__name__}") from exc


def resolve_token(env: dict[str, str] | None = None) -> str | None:
    source = env if env is not None else dict(os.environ)
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        value = source.get(name)
        if value:
            return value
    return None


@dataclass
class GitHubClient:
    token: str | None = None
    transport: Transport = field(default_factory=UrllibTransport)
    max_retries: int = 3
    max_retry_wait: float = 65.0
    sleep: Callable[[float], None] = time.sleep
    requests_made: int = 0
    rate_remaining: int | None = None

    @property
    def authenticated(self) -> bool:
        return bool(self.token)

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _retry_delay(self, response: HttpResponse, attempt: int) -> float:
        """Honor Retry-After / rate-limit reset headers, capped to keep scans bounded."""
        retry_after = response.headers.get("retry-after", "")
        if retry_after.isdigit():
            return min(float(retry_after), self.max_retry_wait)
        if response.headers.get("x-ratelimit-remaining") == "0":
            reset = response.headers.get("x-ratelimit-reset", "")
            if reset.isdigit():
                return max(1.0, min(float(reset) - time.time() + 1.0, self.max_retry_wait))
        return min(2.0 * attempt, 5.0)

    def get(self, path: str, params: dict[str, Any] | None = None) -> tuple[Any, dict[str, str]]:
        url = path if path.startswith("http") else f"{API_ROOT}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        attempt = 0
        while True:
            self.requests_made += 1
            try:
                response = self.transport.get(url, self._headers())
            except GitHubError:
                if attempt < self.max_retries:
                    attempt += 1
                    self.sleep(min(2.0 * attempt, 5.0))
                    continue
                raise
            remaining = response.headers.get("x-ratelimit-remaining")
            if remaining is not None and remaining.isdigit():
                self.rate_remaining = int(remaining)
            if response.status == 200:
                return json.loads(response.body.decode("utf-8") or "null"), response.headers
            retriable = response.status in {403, 429, 500, 502, 503}
            if retriable and attempt < self.max_retries:
                attempt += 1
                self.sleep(self._retry_delay(response, attempt))
                continue
            if response.status == 401 and self.token:
                # Invalid credentials: fall back to unauthenticated requests.
                self.token = None
                attempt += 1
                continue
            raise GitHubError(f"GitHub API {response.status} for {path}")

    # -- endpoints -------------------------------------------------------------
    def search_repositories(self, query: str, sort: str = "stars", per_page: int = 30) -> list[dict[str, Any]]:
        data, _ = self.get(
            "/search/repositories",
            {"q": query, "sort": sort, "order": "desc", "per_page": per_page},
        )
        items = data.get("items", []) if isinstance(data, dict) else []
        return [item for item in items if isinstance(item, dict)]

    def get_repo(self, full_name: str) -> dict[str, Any]:
        data, _ = self.get(f"/repos/{full_name}")
        if not isinstance(data, dict):
            raise GitHubError(f"unexpected repo payload for {full_name}")
        return data

    def commit_count_since(self, full_name: str, since: datetime) -> int | None:
        """Count commits since a date using the pagination Link header (1 request)."""
        try:
            data, headers = self.get(
                f"/repos/{full_name}/commits",
                {"since": since.strftime("%Y-%m-%dT%H:%M:%SZ"), "per_page": 1},
            )
        except GitHubError:
            return None
        if not isinstance(data, list) or not data:
            return 0
        match = re.search(r'[?&]page=(\d+)>; rel="last"', headers.get("link", ""))
        return int(match.group(1)) if match else len(data)

    def latest_commit(self, full_name: str) -> tuple[str | None, str | None]:
        try:
            data, _ = self.get(f"/repos/{full_name}/commits", {"per_page": 1})
        except GitHubError:
            return None, None
        if isinstance(data, list) and data and isinstance(data[0], dict):
            commit = data[0].get("commit", {})
            date = (commit.get("committer") or {}).get("date")
            return (str(date) if date else None), str(data[0].get("sha") or "") or None
        return None, None

    def readme_text(self, full_name: str) -> str:
        try:
            data, _ = self.get(f"/repos/{full_name}/readme")
        except GitHubError:
            return ""
        if isinstance(data, dict) and data.get("encoding") == "base64":
            try:
                return base64.b64decode(str(data.get("content", ""))).decode("utf-8", "replace")
            except (ValueError, TypeError):
                return ""
        return ""


def candidate_from_api(item: dict[str, Any], channel: str, cluster_hint: str | None) -> RepoCandidate:
    full_name = str(item["full_name"])
    license_info = item.get("license") or {}
    spdx = license_info.get("spdx_id") if isinstance(license_info, dict) else None
    return RepoCandidate(
        full_name=full_name,
        source_url=str(item.get("html_url") or f"https://github.com/{full_name}"),
        description=str(item.get("description") or ""),
        stars=int(item.get("stargazers_count") or 0),
        forks=int(item.get("forks_count") or 0),
        pushed_at=item.get("pushed_at"),
        last_commit_date=item.get("pushed_at"),
        license_spdx=str(spdx) if spdx else None,
        topics=[str(t) for t in item.get("topics", []) or []],
        language=item.get("language"),
        archived=bool(item.get("archived", False)),
        source_platform="github",
        discovery_channels=[channel],
        cluster_hints=[cluster_hint] if cluster_hint else [],
        evidence_links=[
            str(item.get("html_url") or f"https://github.com/{full_name}"),
            f"https://api.github.com/repos/{full_name}",
        ],
    )


AI_RELEVANCE_TERMS: tuple[str, ...] = (
    "ai",
    "artificial intelligence",
    "machine learning",
    "ml",
    "deep learning",
    "neural",
    "learning",
    "llm",
    "llms",
    "language model",
    "gpt",
    "transformer",
    "nlp",
    "vision",
    "image",
    "diffusion",
    "agent",
    "agents",
    "agentic",
    "reasoning",
    "model",
    "models",
    "pytorch",
    "tensorflow",
    "embedding",
    "rag",
    "inference",
    "chatbot",
    "assistant",
    "multimodal",
    "reinforcement",
    "generative",
    "codex",
    "claude",
    "gemini",
    "deepseek",
)


def is_list_repo(candidate: RepoCandidate) -> bool:
    """Curated 'awesome' lists are discovery sources, not technique repositories."""
    name = candidate.full_name.split("/")[-1].lower()
    return name == "awesome" or name.startswith("awesome-") or "awesome-list" in candidate.topics


def is_ai_relevant(candidate: RepoCandidate) -> bool:
    """Keep repositories whose name, description or topics carry an AI/ML signal."""
    from ai_repo_scout.ranking import _contains_keyword

    text = " ".join([candidate.full_name, candidate.description, " ".join(candidate.topics)])
    text = text.lower().replace("_", " ").replace("-", " ")
    return any(_contains_keyword(text, term) for term in AI_RELEVANCE_TERMS)


def extract_repos_from_markdown(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for match in _README_REPO.finditer(text):
        name = canonical_github_repo(f"https://github.com/{match.group(1)}/{match.group(2)}")
        if name and name.lower() not in seen:
            seen.add(name.lower())
            found.append(name)
    return found


@dataclass
class DiscoveryResult:
    candidates: list[RepoCandidate]
    errors: list[str]
    requests_made: int
    authenticated: bool
    platform_finds: list[PlatformFind] = field(default_factory=list)


class DiscoveryEngine:
    """Runs the per-cluster GitHub scans and merges multi-platform cross-references."""

    def __init__(
        self,
        client: GitHubClient,
        now: datetime | None = None,
        per_query: int = 20,
        enrich_limit: int = 60,
        recent_days: int = 30,
        min_stars: int = 500,
    ) -> None:
        self.client = client
        self.now = now or datetime.now(UTC)
        self.per_query = per_query
        self.enrich_limit = enrich_limit
        self.recent_days = recent_days
        self.min_stars = min_stars
        self.errors: list[str] = []

    def _merge(self, pool: dict[str, RepoCandidate], cand: RepoCandidate) -> None:
        key = cand.full_name.lower()
        existing = pool.get(key)
        if existing is None:
            pool[key] = cand
            return
        for channel in cand.discovery_channels:
            if channel not in existing.discovery_channels:
                existing.discovery_channels.append(channel)
        for hint in cand.cluster_hints:
            if hint not in existing.cluster_hints:
                existing.cluster_hints.append(hint)
        for link in cand.evidence_links:
            if link not in existing.evidence_links:
                existing.evidence_links.append(link)
        if existing.source_platform == "github" and cand.source_platform != "github":
            existing.source_platform = cand.source_platform

    def scan_cluster(self, cluster: str, pool: dict[str, RepoCandidate]) -> None:
        since = (self.now - timedelta(days=self.recent_days)).strftime("%Y-%m-%d")
        for query in CLUSTER_QUERIES[cluster]:
            plans = (
                (f"{query} stars:>={self.min_stars}", "stars", f"most_starred:{cluster}"),
                (f"{query} pushed:>={since} stars:>=100", "stars", f"recently_active:{cluster}"),
            )
            for q, sort, channel in plans:
                try:
                    items = self.client.search_repositories(q, sort=sort, per_page=self.per_query)
                except GitHubError as exc:
                    self.errors.append(f"{channel}: {exc}")
                    continue
                for item in items:
                    if "full_name" in item:
                        self._merge(pool, candidate_from_api(item, channel, cluster))

    def scan_curated_lists(
        self, pool: dict[str, RepoCandidate], lists: dict[str, str] | None = None, per_list: int = 15
    ) -> None:
        curated = lists if lists is not None else CURATED_LISTS
        for list_name, list_cluster in curated.items():
            repos = extract_repos_from_markdown(self.client.readme_text(list_name))
            added = 0
            for name in repos:
                if added >= per_list:
                    break
                if name.lower() == list_name.lower():
                    continue
                if name.lower() in pool:
                    self._merge(
                        pool,
                        RepoCandidate(
                            full_name=pool[name.lower()].full_name,
                            source_url=pool[name.lower()].source_url,
                            discovery_channels=[f"curated_list:{list_name}"],
                            cluster_hints=[list_cluster],
                            evidence_links=[f"https://github.com/{list_name}"],
                        ),
                    )
                    continue
                try:
                    item = self.client.get_repo(name)
                except GitHubError:
                    continue
                if int(item.get("stargazers_count") or 0) < self.min_stars:
                    continue
                cand = candidate_from_api(item, f"curated_list:{list_name}", list_cluster)
                cand.evidence_links.append(f"https://github.com/{list_name}")
                self._merge(pool, cand)
                added += 1

    def merge_platform_finds(self, pool: dict[str, RepoCandidate], finds: Iterable[PlatformFind]) -> None:
        for find in finds:
            if not find.github_full_name:
                continue
            key = find.github_full_name.lower()
            channel = f"platform:{find.source_platform}"
            links = [link for link in (find.origin_url, find.github_url) if link]
            if key in pool:
                existing = pool[key]
                self._merge(
                    pool,
                    RepoCandidate(
                        full_name=existing.full_name,
                        source_url=existing.source_url,
                        discovery_channels=[channel],
                        cluster_hints=[find.cluster_hint] if find.cluster_hint else [],
                        evidence_links=links,
                    ),
                )
                if find.source_platform != "github":
                    existing.source_platform = find.source_platform
                continue
            try:
                item = self.client.get_repo(find.github_full_name)
            except GitHubError as exc:
                self.errors.append(f"{channel}:{find.github_full_name}: {exc}")
                continue
            cand = candidate_from_api(item, channel, find.cluster_hint)
            cand.source_platform = find.source_platform
            for link in links:
                if link not in cand.evidence_links:
                    cand.evidence_links.append(link)
            self._merge(pool, cand)

    def enrich(self, candidates: list[RepoCandidate]) -> None:
        """Attach 30/90-day commit counts and the latest commit date to the strongest candidates."""
        from ai_repo_scout.ranking import rank_candidates

        preliminary = rank_candidates(candidates, top_n=self.enrich_limit)
        ordered = [item.candidate for item in preliminary]
        for cand in ordered:
            cand.commits_30d = self.client.commit_count_since(cand.full_name, self.now - timedelta(days=30))
            cand.commits_90d = self.client.commit_count_since(cand.full_name, self.now - timedelta(days=90))
            date, sha = self.client.latest_commit(cand.full_name)
            if date:
                cand.last_commit_date = date
            if sha:
                cand.last_commit_sha = sha

    def run(
        self,
        platform_finds: Iterable[PlatformFind] = (),
        curated: bool = True,
        enrich: bool = True,
        clusters: Iterable[str] = CLUSTERS,
    ) -> DiscoveryResult:
        pool: dict[str, RepoCandidate] = {}
        finds = list(platform_finds)
        for cluster in clusters:
            self.scan_cluster(cluster, pool)
        if curated:
            self.scan_curated_lists(pool)
        self.merge_platform_finds(pool, finds)
        candidates = [c for c in pool.values() if not c.archived and not is_list_repo(c) and is_ai_relevant(c)]
        if enrich:
            self.enrich(candidates)
        return DiscoveryResult(
            candidates=candidates,
            errors=list(self.errors),
            requests_made=self.client.requests_made,
            authenticated=self.client.authenticated,
            platform_finds=finds,
        )


def default_client() -> GitHubClient:
    return GitHubClient(token=resolve_token())
