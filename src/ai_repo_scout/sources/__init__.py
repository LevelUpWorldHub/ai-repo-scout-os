"""Discovery source adapters."""

from ai_repo_scout.sources.multi_platform import (
    PlatformFind,
    canonical_github_repo,
    normalize_find,
    normalize_finds,
)

__all__ = ["PlatformFind", "canonical_github_repo", "normalize_find", "normalize_finds"]
