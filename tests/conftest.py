from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from ai_repo_scout.models import RepoCandidate

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "data" / "candidates_snapshot.json"


@pytest.fixture
def snapshot_candidates() -> list[RepoCandidate]:
    data: dict[str, Any] = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    return [RepoCandidate.from_dict(item) for item in data["candidates"]]


def make_candidate(full_name: str, **kwargs: Any) -> RepoCandidate:
    base: dict[str, Any] = {
        "full_name": full_name,
        "source_url": f"https://github.com/{full_name}",
        "stars": 1000,
        "forks": 100,
        "license_spdx": "MIT",
        "pushed_at": "2026-12-01T00:00:00Z",
        "last_commit_date": "2026-12-01T00:00:00Z",
    }
    base.update(kwargs)
    return RepoCandidate(**base)
