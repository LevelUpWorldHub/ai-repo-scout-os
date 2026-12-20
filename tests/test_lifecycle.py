from __future__ import annotations

import json
from pathlib import Path

from ai_repo_scout.audit import AuditLog
from ai_repo_scout.lifecycle import LIFECYCLE_STEPS, LifecycleRunner, LifecycleTarget, propose_name


def _target(license_spdx: str | None = "MIT") -> LifecycleTarget:
    return LifecycleTarget(
        repo_full_name="lucidrains/vit-pytorch",
        source_url="https://github.com/lucidrains/vit-pytorch",
        stars=25600,
        forks=3486,
        last_commit_date="2026-12-19T23:51:29Z",
        last_commit_sha="8b81f69e583023cf13010dcd3c1c3833f09505ef",
        license_spdx=license_spdx,
    )


def test_seven_steps_defined() -> None:
    assert [s[0] for s in LIFECYCLE_STEPS] == [1, 2, 3, 4, 5, 6, 7]


def test_dry_run_plan_is_default_and_writes_evidence(tmp_path: Path) -> None:
    audit = AuditLog(path=tmp_path / "audit.jsonl")
    runner = LifecycleRunner(audit=audit)
    result = runner.run(_target(), tmp_path / "out")
    plan = result["plan"]
    assert plan["dry_run"] is True
    assert plan["eligible_for_republish"] is True
    assert plan["publish_repo"] == "LevelUpWorldHub/vit-pytorch-grok-lab"
    assert len(plan["steps"]) == 7
    out = tmp_path / "out" / "lucidrains-vit-pytorch"
    for name in ("plan.json", "EVIDENCE.json", "EVIDENCE.md", "DIFF_SUMMARY.md"):
        assert (out / name).exists()
    evidence = json.loads((out / "EVIDENCE.json").read_text(encoding="utf-8"))
    assert evidence["original_source_url"] == "https://github.com/lucidrains/vit-pytorch"
    assert evidence["stars"] == 25600
    assert evidence["last_commit_date"] == "2026-12-19T23:51:29Z"
    assert "dry-run" in (out / "DIFF_SUMMARY.md").read_text(encoding="utf-8")
    records = AuditLog.read(tmp_path / "audit.jsonl")
    assert [r["step"] for r in records] == ["lifecycle.plan", "lifecycle.write_reports"]
    assert all(r["dry_run"] for r in records)


def test_copyleft_blocks_write_and_publish_steps(tmp_path: Path) -> None:
    plan = LifecycleRunner().plan(_target("AGPL-3.0"))
    assert plan.license_status == "copyleft_review_required"
    assert plan.eligible is False
    blocked = {s.number for s in plan.steps if s.status == "blocked"}
    assert blocked == {3, 4, 6, 7}
    assert any("copyleft" in b for b in plan.blockers)


def test_unknown_license_blocked() -> None:
    plan = LifecycleRunner().plan(_target(None))
    assert plan.license_status == "unknown_blocked"
    assert plan.eligible is False


def test_propose_name_is_distinct() -> None:
    assert propose_name("rasbt/reasoning-from-scratch") == "reasoning-from-scratch-grok-lab"
    assert propose_name("a/b-grok-lab") == "b-grok-lab"


def test_diff_summary_records_changes() -> None:
    runner = LifecycleRunner()
    plan = runner.plan(_target(), dry_run=False)
    summary = runner.diff_summary(plan, {"tests_passing": 10}, {"tests_passing": 12}, ["fixed bug"])
    assert "| tests_passing | 10 | 12 |" in summary
    assert "- fixed bug" in summary
