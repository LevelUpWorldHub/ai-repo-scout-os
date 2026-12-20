"""AI Repo Scout OS: the definitive curated source for learning AI innovation with Grok."""

from ai_repo_scout.license_gate import LicenseStatus, classify_license
from ai_repo_scout.ranking import CLUSTERS, rank_candidates
from ai_repo_scout.seals import Seals, SealViolationError

__version__ = "1.0.0"

__all__ = [
    "CLUSTERS",
    "LicenseStatus",
    "SealViolationError",
    "Seals",
    "__version__",
    "classify_license",
    "rank_candidates",
]
