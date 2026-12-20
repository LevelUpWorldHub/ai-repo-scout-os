"""Multi-platform cross-reference adapter.

Normalizes AI/ML finds surfaced by Google, Bing, arXiv, Hugging Face, Gemini, ChatGPT,
Perplexity, DeepSeek and other platforms back to their canonical GitHub repository while
preserving the originating ``source_platform``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

KNOWN_PLATFORMS: tuple[str, ...] = (
    "github",
    "google",
    "bing",
    "arxiv",
    "huggingface",
    "gemini",
    "chatgpt",
    "perplexity",
    "deepseek",
    "claude",
    "grok",
    "paperswithcode",
    "web",
)

_PLATFORM_ALIASES: dict[str, str] = {
    "google search": "google",
    "google-search": "google",
    "bing search": "bing",
    "microsoft bing": "bing",
    "arxiv.org": "arxiv",
    "hf": "huggingface",
    "hugging face": "huggingface",
    "huggingface.co": "huggingface",
    "google gemini": "gemini",
    "openai": "chatgpt",
    "chat gpt": "chatgpt",
    "openai chatgpt": "chatgpt",
    "perplexity.ai": "perplexity",
    "deepseek.com": "deepseek",
    "papers with code": "paperswithcode",
    "paperswithcode.com": "paperswithcode",
    "xai": "grok",
    "github.com": "github",
}

_GITHUB_URL = re.compile(
    r"(?:https?://)?(?:www\.)?github\.com/(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/"
    r"(?P<repo>[A-Za-z0-9._-]+)",
    re.IGNORECASE,
)
_SHORTHAND = re.compile(r"^gh:(?P<owner>[A-Za-z0-9-]+)/(?P<repo>[A-Za-z0-9._-]+)$", re.IGNORECASE)

_RESERVED_OWNERS: frozenset[str] = frozenset(
    {
        "topics",
        "orgs",
        "features",
        "marketplace",
        "sponsors",
        "collections",
        "trending",
        "search",
        "about",
        "settings",
        "login",
        "explore",
        "apps",
        "site",
    }
)
_RESERVED_REPOS: frozenset[str] = frozenset(set())


def normalize_platform(name: str | None) -> str:
    if not name:
        return "web"
    key = name.strip().lower()
    if key in _PLATFORM_ALIASES:
        return _PLATFORM_ALIASES[key]
    key = key.replace(" ", "").replace("_", "")
    for known in KNOWN_PLATFORMS:
        if key == known:
            return known
    return name.strip().lower().replace(" ", "_")


def canonical_github_repo(text: str | None) -> str | None:
    """Extract ``owner/repo`` from a GitHub URL, ``gh:owner/repo`` shorthand or free text."""
    if not text:
        return None
    candidate = text.strip()
    short = _SHORTHAND.match(candidate)
    match = short or _GITHUB_URL.search(candidate)
    if not match:
        return None
    owner = match.group("owner")
    repo = match.group("repo")
    repo = repo.rstrip(".")
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if owner.lower() in _RESERVED_OWNERS or not repo or repo in _RESERVED_REPOS:
        return None
    return f"{owner}/{repo}"


def infer_platform_from_url(url: str | None) -> str | None:
    if not url:
        return None
    host = urlparse(url if "://" in url else f"https://{url}").netloc.lower()
    for needle, platform in (
        ("github.com", "github"),
        ("arxiv.org", "arxiv"),
        ("huggingface.co", "huggingface"),
        ("paperswithcode.com", "paperswithcode"),
        ("deepseek.com", "deepseek"),
        ("perplexity.ai", "perplexity"),
        ("bing.com", "bing"),
        ("google.", "google"),
    ):
        if needle in host:
            return platform
    return None


@dataclass
class PlatformFind:
    """A normalized multi-platform find."""

    title: str
    source_platform: str
    origin_url: str
    github_full_name: str | None
    github_url: str | None
    cluster_hint: str | None = None
    notes: str = ""
    extra_links: list[str] = field(default_factory=list)

    @property
    def cross_referenced(self) -> bool:
        return self.github_full_name is not None

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "source_platform": self.source_platform,
            "origin_url": self.origin_url,
            "github_full_name": self.github_full_name,
            "github_url": self.github_url,
            "cluster_hint": self.cluster_hint,
            "notes": self.notes,
            "extra_links": list(self.extra_links),
            "cross_referenced": self.cross_referenced,
        }


def normalize_find(raw: dict[str, Any]) -> PlatformFind:
    """Normalize one raw find from any platform.

    Recognized keys: ``title``, ``source_platform`` (or ``platform``), ``url``,
    ``github_url``, ``github_repo``, ``links`` (list of URLs), ``text`` (free text that
    may mention a GitHub URL), ``cluster_hint``, ``notes``.
    """
    origin_url = str(raw.get("url") or raw.get("origin_url") or "")
    platform = raw.get("source_platform") or raw.get("platform")
    normalized_platform = (
        normalize_platform(str(platform)) if platform else infer_platform_from_url(origin_url) or "web"
    )
    links = [str(link) for link in raw.get("links", []) if link]
    search_order: list[str] = []
    for key in ("github_url", "github_repo", "repo"):
        if raw.get(key):
            search_order.append(str(raw[key]))
    search_order.append(origin_url)
    search_order.extend(links)
    if raw.get("text"):
        search_order.append(str(raw["text"]))
    full_name: str | None = None
    for item in search_order:
        if "/" in item and "github" not in item.lower() and not item.lower().startswith("gh:"):
            # bare owner/repo form
            if re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", item.strip()):
                full_name = item.strip()
                break
            continue
        full_name = canonical_github_repo(item)
        if full_name:
            break
    hint = raw.get("cluster_hint")
    return PlatformFind(
        title=str(raw.get("title") or full_name or origin_url),
        source_platform=normalized_platform,
        origin_url=origin_url,
        github_full_name=full_name,
        github_url=f"https://github.com/{full_name}" if full_name else None,
        cluster_hint=str(hint) if hint else None,
        notes=str(raw.get("notes") or ""),
        extra_links=links,
    )


def normalize_finds(raws: Iterable[dict[str, Any]]) -> list[PlatformFind]:
    return [normalize_find(raw) for raw in raws]


def merge_platforms(finds: Iterable[PlatformFind]) -> dict[str, list[str]]:
    """Map lowercase ``owner/repo`` to the sorted distinct platforms that surfaced it."""
    merged: dict[str, set[str]] = {}
    for find in finds:
        if find.github_full_name:
            merged.setdefault(find.github_full_name.lower(), set()).add(find.source_platform)
    return {k: sorted(v) for k, v in sorted(merged.items())}
