"""Hard seals: zero spend, Inform-only default, no external posts beyond the
pre-approved LevelUpWorldHub GitHub publish, and no push/force-push to upstream remotes."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any


class SealViolationError(RuntimeError):
    """Raised when an action would breach a hard seal."""


_GITHUB_REMOTE = re.compile(
    r"^(?:https?://(?:[^@/]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/|github:)"
    r"(?P<owner>[^/]+)/(?P<repo>[^/]+?)(?:\.git)?/?$",
    re.IGNORECASE,
)


def remote_owner(remote: str) -> str | None:
    """Return the GitHub owner of a remote URL, or None if it is not a GitHub remote."""
    match = _GITHUB_REMOTE.match(remote.strip())
    return match.group("owner") if match else None


@dataclass(frozen=True)
class Seals:
    owner: str = "LevelUpWorldHub"
    default_mode: str = "inform_only"
    spend_sealed: bool = True
    daily_usd: float = 0.0
    external_posts_sealed: bool = True
    allowed_actions: tuple[str, ...] = ("github_publish",)
    upstream_force_push_forbidden: bool = True

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Seals:
        spend = data.get("spend", {})
        posts = data.get("external_posts", {})
        force = data.get("upstream_force_push", {})
        return cls(
            owner=str(data.get("owner", "LevelUpWorldHub")),
            default_mode=str(data.get("default_mode", "inform_only")),
            spend_sealed=bool(spend.get("sealed", True)),
            daily_usd=float(spend.get("daily_usd", 0)),
            external_posts_sealed=bool(posts.get("sealed", True)),
            allowed_actions=tuple(posts.get("allowed_actions", ["github_publish"])),
            upstream_force_push_forbidden=bool(force.get("forbidden", True)),
        )

    @classmethod
    def load(cls, path: str | Path | None = None) -> Seals:
        """Load seals from a JSON file, defaulting to the packaged config."""
        if path is not None:
            raw = Path(path).read_text(encoding="utf-8")
        else:
            raw = resources.files("ai_repo_scout").joinpath("data/seals.json").read_text("utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("seals config must be a JSON object")
        seals = cls.from_dict(data)
        seals._assert_config_integrity()
        return seals

    def _assert_config_integrity(self) -> None:
        if self.daily_usd != 0 or not self.spend_sealed:
            raise SealViolationError("seals config weakens the zero-spend seal")
        if not self.external_posts_sealed:
            raise SealViolationError("seals config weakens the external-posts seal")
        if not self.upstream_force_push_forbidden:
            raise SealViolationError("seals config weakens the upstream force-push seal")
        if self.default_mode != "inform_only":
            raise SealViolationError("default_mode must be inform_only")

    # -- spend -----------------------------------------------------------------
    def check_spend(self, amount_usd: float, purpose: str = "") -> None:
        if amount_usd < 0:
            raise ValueError("spend amount cannot be negative")
        if amount_usd > 0:
            suffix = f" for {purpose}" if purpose else ""
            raise SealViolationError(f"zero-spend seal: refusing spend of {amount_usd:.2f} USD{suffix}")

    # -- external posts --------------------------------------------------------
    def check_external_post(self, target: str, action: str = "post") -> None:
        """Allow only a GitHub publish whose target repository is owned by LevelUpWorldHub."""
        owner = remote_owner(target) if target.startswith(("http", "git@", "ssh:", "github:")) else None
        if owner is None and "/" in target and " " not in target:
            owner = target.split("/", 1)[0]
        if action in self.allowed_actions and owner is not None and owner.lower() == self.owner.lower():
            return
        raise SealViolationError(
            f"external-posts seal: '{action}' to '{target}' is not permitted; "
            f"only github_publish under {self.owner} is pre-approved"
        )

    # -- pushes ----------------------------------------------------------------
    def check_push(self, remote: str, force: bool = False) -> None:
        owner = remote_owner(remote)
        if force:
            raise SealViolationError(f"force-push is forbidden on every remote (target: {remote})")
        if owner is None or owner.lower() != self.owner.lower():
            raise SealViolationError(
                f"upstream push seal: refusing to push to '{remote}'; "
                f"pushes are only allowed to repositories owned by {self.owner}"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "owner": self.owner,
            "default_mode": self.default_mode,
            "spend": {"sealed": self.spend_sealed, "daily_usd": self.daily_usd},
            "external_posts": {
                "sealed": self.external_posts_sealed,
                "allowed_actions": list(self.allowed_actions),
                "allowed_targets": [f"github:{self.owner}"],
            },
            "upstream_force_push": {"forbidden": self.upstream_force_push_forbidden},
        }
