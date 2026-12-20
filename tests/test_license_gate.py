from __future__ import annotations

import pytest

from ai_repo_scout.license_gate import (
    LicenseStatus,
    classify_license,
    may_modify_and_republish,
    normalize_spdx,
)


@pytest.mark.parametrize("spdx", ["MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "MPL-2.0", "ISC"])
def test_permissive_allowlist(spdx: str) -> None:
    assert classify_license(spdx) is LicenseStatus.PERMISSIVE_APPROVED
    assert may_modify_and_republish(spdx)


@pytest.mark.parametrize("spdx", ["mit", "Apache 2.0", "BSD"])
def test_permissive_aliases(spdx: str) -> None:
    assert classify_license(spdx) is LicenseStatus.PERMISSIVE_APPROVED


@pytest.mark.parametrize("spdx", ["GPL-2.0", "GPL-3.0", "AGPL-3.0", "LGPL-2.1", "LGPL-3.0", "AGPL-3.0-only"])
def test_copyleft_requires_review(spdx: str) -> None:
    assert classify_license(spdx) is LicenseStatus.COPYLEFT_REVIEW_REQUIRED
    assert not may_modify_and_republish(spdx)


@pytest.mark.parametrize("spdx", [None, "", "NOASSERTION", "CC-BY-4.0", "Proprietary", "Unlicense"])
def test_unknown_or_missing_blocked(spdx: str | None) -> None:
    assert classify_license(spdx) is LicenseStatus.UNKNOWN_BLOCKED
    assert not may_modify_and_republish(spdx)


def test_normalize_spdx() -> None:
    assert normalize_spdx("NOASSERTION") is None
    assert normalize_spdx(" mit ") == "MIT"
    assert normalize_spdx("CC-BY-4.0") == "CC-BY-4.0"


def test_status_values_match_schema() -> None:
    assert {s.value for s in LicenseStatus} == {
        "permissive_approved",
        "copyleft_review_required",
        "unknown_blocked",
    }
