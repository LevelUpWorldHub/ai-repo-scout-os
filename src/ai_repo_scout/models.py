"""Shared data models for discovered repositories."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class RepoCandidate:
    """A normalized repository candidate discovered from any source platform."""

    full_name: str
    source_url: str
    description: str = ""
    stars: int = 0
    forks: int = 0
    pushed_at: str | None = None
    last_commit_date: str | None = None
    last_commit_sha: str | None = None
    license_spdx: str | None = None
    topics: list[str] = field(default_factory=list)
    language: str | None = None
    archived: bool = False
    commits_30d: int | None = None
    commits_90d: int | None = None
    source_platform: str = "github"
    discovery_channels: list[str] = field(default_factory=list)
    cluster_hints: list[str] = field(default_factory=list)
    evidence_links: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RepoCandidate:
        known = set(cls.__dataclass_fields__)
        kwargs = {k: v for k, v in data.items() if k in known}
        if "full_name" not in kwargs:
            raise ValueError("candidate is missing 'full_name'")
        kwargs.setdefault("source_url", f"https://github.com/{kwargs['full_name']}")
        return cls(**kwargs)


@dataclass
class RankedRepo:
    """A candidate with its cluster assignment, composite score and breakdown."""

    candidate: RepoCandidate
    cluster: str
    category: str
    score: float
    breakdown: dict[str, float]
    license_status: str
    rank: int = 0

    def to_dict(self) -> dict[str, Any]:
        data = self.candidate.to_dict()
        data.update(
            {
                "rank": self.rank,
                "cluster": self.cluster,
                "category": self.category,
                "composite_score": self.score,
                "score_breakdown": self.breakdown,
                "license_status": self.license_status,
            }
        )
        return data
