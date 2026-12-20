"""License compliance gate.

Only permissive licenses (MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, MPL-2.0, ISC)
are approved for modification and redistribution. Copyleft licenses (GPL, AGPL, LGPL)
are queued for human review and never auto-published. Missing, unknown or proprietary
licenses are blocked.
"""

from __future__ import annotations

from enum import StrEnum

PERMISSIVE_ALLOWLIST: frozenset[str] = frozenset(
    {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "MPL-2.0", "ISC"}
)
COPYLEFT_PREFIXES: tuple[str, ...] = ("GPL-", "AGPL-", "LGPL-")
COPYLEFT_EXACT: frozenset[str] = frozenset({"GPL", "AGPL", "LGPL"})


class LicenseStatus(StrEnum):
    PERMISSIVE_APPROVED = "permissive_approved"
    COPYLEFT_REVIEW_REQUIRED = "copyleft_review_required"
    UNKNOWN_BLOCKED = "unknown_blocked"


_ALIASES: dict[str, str] = {
    "mit license": "MIT",
    "apache 2.0": "Apache-2.0",
    "apache-2": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "bsd": "BSD-3-Clause",
    "bsd-3": "BSD-3-Clause",
    "bsd-2": "BSD-2-Clause",
    "mpl 2.0": "MPL-2.0",
}


def normalize_spdx(spdx: str | None) -> str | None:
    """Normalize an SPDX identifier's casing/aliases; returns None when absent."""
    if spdx is None:
        return None
    value = spdx.strip()
    if not value or value.upper() in {"NOASSERTION", "NONE", "NULL"}:
        return None
    alias = _ALIASES.get(value.lower())
    if alias:
        return alias
    canonical = {p.lower(): p for p in PERMISSIVE_ALLOWLIST}
    if value.lower() in canonical:
        return canonical[value.lower()]
    return value


def classify_license(spdx: str | None) -> LicenseStatus:
    """Classify a license SPDX id into the compliance gate status."""
    value = normalize_spdx(spdx)
    if value is None:
        return LicenseStatus.UNKNOWN_BLOCKED
    if value in PERMISSIVE_ALLOWLIST:
        return LicenseStatus.PERMISSIVE_APPROVED
    upper = value.upper()
    if upper in COPYLEFT_EXACT or upper.startswith(COPYLEFT_PREFIXES):
        return LicenseStatus.COPYLEFT_REVIEW_REQUIRED
    return LicenseStatus.UNKNOWN_BLOCKED


def may_modify_and_republish(spdx: str | None) -> bool:
    """True only when the license is on the permissive allowlist."""
    return classify_license(spdx) is LicenseStatus.PERMISSIVE_APPROVED
