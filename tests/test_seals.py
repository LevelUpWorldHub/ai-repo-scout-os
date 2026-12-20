from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai_repo_scout.seals import Seals, SealViolationError, remote_owner

ROOT = Path(__file__).resolve().parents[1]


def test_packaged_and_repo_config_agree() -> None:
    packaged = Seals.load()
    repo = Seals.load(ROOT / "config" / "seals.json")
    assert packaged == repo
    assert packaged.default_mode == "inform_only"
    assert packaged.daily_usd == 0


def test_zero_spend_allowed_but_any_spend_blocked() -> None:
    seals = Seals.load()
    seals.check_spend(0)
    with pytest.raises(SealViolationError):
        seals.check_spend(0.01, "paid API")
    with pytest.raises(ValueError):
        seals.check_spend(-1)


@pytest.mark.parametrize(
    "target",
    [
        "https://github.com/LevelUpWorldHub/ai-repo-scout-os",
        "git@github.com:LevelUpWorldHub/example.git",
        "LevelUpWorldHub/some-repo",
    ],
)
def test_github_publish_under_owner_allowed(target: str) -> None:
    Seals.load().check_external_post(target, "github_publish")


@pytest.mark.parametrize(
    ("target", "action"),
    [
        ("https://x.com/LevelUpAIDIS", "post"),
        ("https://github.com/LevelUpWorldHub/ai-repo-scout-os", "post"),
        ("https://github.com/tensorflow/tensorflow", "github_publish"),
        ("slack:#general", "message"),
        ("mailto:someone@example.com", "email"),
    ],
)
def test_external_posts_blocked(target: str, action: str) -> None:
    with pytest.raises(SealViolationError):
        Seals.load().check_external_post(target, action)


def test_push_rules() -> None:
    seals = Seals.load()
    seals.check_push("https://github.com/LevelUpWorldHub/ai-repo-scout-os.git")
    with pytest.raises(SealViolationError):
        seals.check_push("https://github.com/LevelUpWorldHub/ai-repo-scout-os.git", force=True)
    with pytest.raises(SealViolationError):
        seals.check_push("https://github.com/rasbt/reasoning-from-scratch.git")
    with pytest.raises(SealViolationError):
        seals.check_push("https://gitlab.com/LevelUpWorldHub/x")


def test_remote_owner_parsing() -> None:
    assert remote_owner("https://x-access-token:abc@github.com/LevelUpWorldHub/repo.git") == "LevelUpWorldHub"
    assert remote_owner("ssh://git@github.com/Other/repo") == "Other"
    assert remote_owner("https://example.com/a/b") is None


@pytest.mark.parametrize(
    "mutation",
    [
        {"spend": {"sealed": True, "daily_usd": 5}},
        {"spend": {"sealed": False, "daily_usd": 0}},
        {"external_posts": {"sealed": False}},
        {"upstream_force_push": {"forbidden": False}},
        {"default_mode": "act"},
    ],
)
def test_weakened_config_rejected(tmp_path: Path, mutation: dict[str, object]) -> None:
    data = json.loads((ROOT / "config" / "seals.json").read_text(encoding="utf-8"))
    data.update(mutation)
    path = tmp_path / "seals.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SealViolationError):
        Seals.load(path)
