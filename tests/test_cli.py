from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai_repo_scout.cli import main

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "data" / "candidates_snapshot.json"


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "ai-repo-scout" in capsys.readouterr().out


def test_scan_offline_generates_top20_and_packs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    audit = tmp_path / "audit.jsonl"
    code = main(
        [
            "--audit-log",
            str(audit),
            "scan",
            "--dry-run",
            "--candidates",
            str(SNAPSHOT),
            "--output",
            str(tmp_path / "out"),
        ]
    )
    assert code == 0
    report = json.loads((tmp_path / "out" / "top.json").read_text(encoding="utf-8"))
    assert len(report["entries"]) == 20
    assert report["dry_run"] is True
    for entry in report["entries"]:
        for key in (
            "reasoning_pattern",
            "modality",
            "source_platform",
            "agent_paradigm",
            "tool_use_pattern",
            "grok_learning_path",
        ):
            assert entry[key]
    packs = list((tmp_path / "out" / "memory_packs").glob("*.json"))
    assert len(packs) >= 20
    assert "Top ranked" in capsys.readouterr().out
    steps = [json.loads(line)["step"] for line in audit.read_text(encoding="utf-8").splitlines()]
    assert steps == ["discovery.load_candidates", "ranking.rank_candidates", "memory_packs.generate_and_dedupe"]


def test_scan_dedupes_against_previous_hashes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "out"
    args = ["scan", "--candidates", str(SNAPSHOT), "--output", str(out)]
    assert main(args) == 0
    assert main(args) == 0
    assert "20 duplicates skipped" in capsys.readouterr().out


def test_scan_with_platform_finds_sets_source_platform(tmp_path: Path) -> None:
    finds = tmp_path / "finds.json"
    finds.write_text(
        json.dumps([{"platform": "Gemini", "url": "https://github.com/lucidrains/vit-pytorch"}]), encoding="utf-8"
    )
    out = tmp_path / "out"
    assert main(["scan", "--candidates", str(SNAPSHOT), "--platform-finds", str(finds), "--output", str(out)]) == 0
    report = json.loads((out / "top.json").read_text(encoding="utf-8"))
    vit = next(e for e in report["entries"] if e["repo_full_name"] == "lucidrains/vit-pytorch")
    assert vit["source_platform"] == "gemini"


def test_packs_validate_command(tmp_path: Path) -> None:
    out = tmp_path / "out"
    main(["scan", "--candidates", str(SNAPSHOT), "--output", str(out)])
    pack = out / "memory_packs" / "lucidrains--vit-pytorch.json"
    assert pack.exists()
    assert main(["packs", "--input", str(pack)]) == 0
    assert main(["packs", "--input", str(out / "top.json")]) == 0


def test_lifecycle_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = tmp_path / "target.json"
    target.write_text(
        json.dumps(
            {
                "repo_full_name": "rasbt/reasoning-from-scratch",
                "stars": 6253,
                "license_spdx": "Apache-2.0",
                "last_commit_date": "2026-12-03T02:22:00Z",
            }
        ),
        encoding="utf-8",
    )
    assert main(["lifecycle", "--target", str(target), "--output", str(tmp_path / "lc")]) == 0
    plan = json.loads(capsys.readouterr().out)[0]
    assert plan["dry_run"] is True and plan["eligible_for_republish"] is True


def test_license_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["license", "MIT", "GPL-3.0", "none"]) == 0
    out = capsys.readouterr().out
    assert "permissive_approved" in out and "copyleft_review_required" in out and "unknown_blocked" in out


def test_seals_command_blocks_spend_and_upstream_push() -> None:
    assert main(["seals", "--check-spend", "0"]) == 0
    assert main(["seals", "--check-spend", "2.5"]) == 3
    assert main(["seals", "--check-push", "https://github.com/tensorflow/tensorflow"]) == 3
    assert main(["seals", "--check-push", "https://github.com/LevelUpWorldHub/x", "--force"]) == 3
    assert main(["seals", "--check-post", "https://x.com/a"]) == 3
    assert main(["seals", "--check-post", "LevelUpWorldHub/x", "--action", "github_publish"]) == 0
