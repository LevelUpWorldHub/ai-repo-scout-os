"""Seven-step autopilot lifecycle planner/runner.

Steps: (1) clone and read, (2) static analysis and tests, (3) fix bugs, (4) upgrade
dependencies and modernize the build, (5) rebuild and verify, (6) rename, (7) republish
under LevelUpWorldHub with README, credits and the evidence-linked memory pack.

Dry-run is the default: the runner produces the plan, evidence files and audit trail
without cloning, modifying or publishing anything. The license gate and hard seals are
checked before any step that would write or publish.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ai_repo_scout.audit import AuditLog, iso_utc
from ai_repo_scout.license_gate import LicenseStatus, classify_license
from ai_repo_scout.seals import Seals

LIFECYCLE_STEPS: tuple[tuple[int, str, str], ...] = (
    (1, "clone_and_read", "Clone the source into a local workspace and read the code, tests and build files."),
    (
        2,
        "analyze_and_test",
        "Run static analysis (ruff/mypy or language equivalents) and the test suite to surface bugs.",
    ),
    (3, "fix_bugs", "Fix identified bugs with small, reviewable patches."),
    (4, "upgrade_dependencies", "Upgrade dependencies and modernize the build configuration."),
    (5, "rebuild_and_verify", "Rebuild and verify that the full test suite passes."),
    (6, "rename", "Rename the project with a clear, original name reflecting the improvement."),
    (7, "republish", "Publish as a new public repository under LevelUpWorldHub with README, credits and memory pack."),
)

WRITE_STEPS: frozenset[int] = frozenset({3, 4, 6, 7})

CommandRunner = Callable[[list[str], Path | None], "CommandResult"]


@dataclass
class CommandResult:
    args: list[str]
    returncode: int
    stdout: str
    stderr: str


def subprocess_runner(args: list[str], cwd: Path | None = None) -> CommandResult:
    completed = subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)
    return CommandResult(args, completed.returncode, completed.stdout, completed.stderr)


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "project"


def propose_name(original_full_name: str, suffix: str = "grok-lab") -> str:
    """Derive a clear, original republish name distinct from the upstream name."""
    base = slugify(original_full_name.split("/")[-1])
    clean_suffix = slugify(suffix)
    if base.endswith("-" + clean_suffix):
        return base
    return f"{base}-{clean_suffix}"


@dataclass
class LifecycleTarget:
    repo_full_name: str
    source_url: str
    stars: int
    last_commit_date: str
    license_spdx: str | None
    last_commit_sha: str | None = None
    forks: int = 0
    new_name: str | None = None
    memory_pack: dict[str, Any] | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LifecycleTarget:
        full_name = str(data["repo_full_name"])
        return cls(
            repo_full_name=full_name,
            source_url=str(data.get("source_url") or f"https://github.com/{full_name}"),
            stars=int(data.get("stars") or 0),
            forks=int(data.get("forks") or 0),
            last_commit_date=str(data.get("last_commit_date") or ""),
            license_spdx=data.get("license_spdx"),
            last_commit_sha=data.get("last_commit_sha"),
            new_name=data.get("new_name"),
            memory_pack=data.get("memory_pack"),
        )


@dataclass
class StepPlan:
    number: int
    name: str
    description: str
    mode: str  # "read" | "write" | "publish"
    status: str  # planned | blocked | skip
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "number": self.number,
            "name": self.name,
            "description": self.description,
            "mode": self.mode,
            "status": self.status,
            "reason": self.reason,
        }


@dataclass
class LifecyclePlan:
    target: LifecycleTarget
    license_status: str
    eligible: bool
    publish_repo: str
    dry_run: bool
    steps: list[StepPlan] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "repo_full_name": self.target.repo_full_name,
            "source_url": self.target.source_url,
            "license_spdx": self.target.license_spdx,
            "license_status": self.license_status,
            "eligible_for_republish": self.eligible,
            "publish_repo": self.publish_repo,
            "dry_run": self.dry_run,
            "blockers": list(self.blockers),
            "steps": [s.to_dict() for s in self.steps],
        }


class LifecycleRunner:
    def __init__(
        self,
        seals: Seals | None = None,
        audit: AuditLog | None = None,
        owner: str = "LevelUpWorldHub",
        command_runner: CommandRunner = subprocess_runner,
    ) -> None:
        self.seals = seals or Seals.load()
        self.audit = audit or AuditLog()
        self.owner = owner
        self.command_runner = command_runner

    def plan(self, target: LifecycleTarget, dry_run: bool = True) -> LifecyclePlan:
        status = classify_license(target.license_spdx)
        new_name = target.new_name or propose_name(target.repo_full_name)
        publish_repo = f"{self.owner}/{slugify(new_name)}"
        plan = LifecyclePlan(
            target=target,
            license_status=status.value,
            eligible=status is LicenseStatus.PERMISSIVE_APPROVED,
            publish_repo=publish_repo,
            dry_run=dry_run,
        )
        if status is LicenseStatus.COPYLEFT_REVIEW_REQUIRED:
            plan.blockers.append(
                f"license {target.license_spdx} is copyleft: flagged for human review, never auto-published"
            )
        elif status is LicenseStatus.UNKNOWN_BLOCKED:
            plan.blockers.append(
                f"license {target.license_spdx or 'missing'} is missing/unknown/non-permissive: blocked"
            )
        try:
            self.seals.check_external_post(f"https://github.com/{publish_repo}", "github_publish")
            self.seals.check_push(f"https://github.com/{publish_repo}")
            self.seals.check_spend(0)
        except Exception as exc:
            plan.blockers.append(str(exc))
            plan.eligible = False

        for number, name, description in LIFECYCLE_STEPS:
            if number == 7:
                mode = "publish"
            elif number in WRITE_STEPS:
                mode = "write"
            else:
                mode = "read"
            step_status = "planned"
            reason = "dry-run: planned only, no changes made" if dry_run else ""
            if not plan.eligible and number in WRITE_STEPS:
                step_status = "blocked"
                reason = "; ".join(plan.blockers)
            elif dry_run and number in WRITE_STEPS:
                step_status = "planned"
            plan.steps.append(StepPlan(number, name, description, mode, step_status, reason))
        self.audit.record(
            "lifecycle.plan",
            status="blocked" if not plan.eligible else "planned",
            path=target.source_url,
            inputs={"repo": target.repo_full_name, "license_spdx": target.license_spdx, "dry_run": dry_run},
            outputs={"publish_repo": publish_repo, "eligible": plan.eligible, "blockers": plan.blockers},
            dry_run=dry_run,
        )
        return plan

    def clone_for_analysis(self, target: LifecycleTarget, workdir: Path) -> CommandResult:
        """Read-only clone of the upstream into a local workspace (step 1)."""
        destination = workdir / slugify(target.repo_full_name)
        result = self.command_runner(["git", "clone", "--quiet", target.source_url, str(destination)], None)
        self.audit.record(
            "lifecycle.clone_and_read",
            status="pass" if result.returncode == 0 else "fail",
            path=destination,
            inputs={"source_url": target.source_url},
            outputs={"returncode": result.returncode},
            dry_run=False,
        )
        return result

    def evidence(self, plan: LifecyclePlan) -> dict[str, Any]:
        t = plan.target
        pack = t.memory_pack
        return {
            "original_repo": t.repo_full_name,
            "original_source_url": t.source_url,
            "stars": t.stars,
            "forks": t.forks,
            "last_commit_date": t.last_commit_date,
            "last_commit_sha": t.last_commit_sha,
            "license_spdx": t.license_spdx,
            "license_status": plan.license_status,
            "republished_as": plan.publish_repo,
            "eligible_for_republish": plan.eligible,
            "memory_pack_id": pack.get("pack_id") if pack else None,
            "memory_pack_sha256": pack.get("content_sha256") if pack else None,
            "generated_at": iso_utc(),
            "upstream_policy": "Never force-push to the original upstream; all work happens on owned copies.",
        }

    def evidence_markdown(self, evidence: dict[str, Any]) -> str:
        lines = [
            f"# Evidence: {evidence['original_repo']}",
            "",
            f"- Original source: {evidence['original_source_url']}",
            f"- Stars: {evidence['stars']} | Forks: {evidence['forks']}",
            f"- Last commit: {evidence['last_commit_date']} ({evidence['last_commit_sha'] or 'sha not recorded'})",
            f"- License: {evidence['license_spdx'] or 'none detected'} ({evidence['license_status']})",
            f"- Republished as: {evidence['republished_as']}",
            f"- Eligible for republish: {evidence['eligible_for_republish']}",
            f"- Memory pack: {evidence['memory_pack_id'] or 'not attached'}",
            f"- Generated at: {evidence['generated_at']}",
            "",
            f"{evidence['upstream_policy']}",
            "",
        ]
        return "\n".join(lines)

    def diff_summary(
        self,
        plan: LifecyclePlan,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
        changes: list[str] | None = None,
    ) -> str:
        before = before or {}
        after = after or {}
        keys = sorted(set(before) | set(after))
        lines = [
            f"# Before/after diff summary: {plan.target.repo_full_name}",
            "",
            f"- Mode: {'dry-run (no changes applied)' if plan.dry_run else 'executed'}",
            f"- License gate: {plan.license_status}",
            f"- Target publish repo: {plan.publish_repo}",
            "",
            "| Metric | Before | After |",
            "| --- | --- | --- |",
        ]
        for key in keys:
            lines.append(f"| {key} | {before.get(key, 'n/a')} | {after.get(key, 'n/a')} |")
        lines.extend(["", "## Changes", ""])
        if changes:
            lines.extend(f"- {c}" for c in changes)
        elif plan.dry_run:
            lines.append("- None: dry-run plan only.")
        else:
            lines.append("- No changes recorded.")
        lines.extend(["", "## Step status", ""])
        for step in plan.steps:
            lines.append(f"{step.number}. {step.name}: {step.status}" + (f" ({step.reason})" if step.reason else ""))
        lines.append("")
        return "\n".join(lines)

    def run(
        self,
        target: LifecycleTarget,
        out_dir: Path,
        dry_run: bool = True,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
        changes: list[str] | None = None,
    ) -> dict[str, Any]:
        plan = self.plan(target, dry_run=dry_run)
        repo_dir = out_dir / slugify(target.repo_full_name)
        repo_dir.mkdir(parents=True, exist_ok=True)
        evidence = self.evidence(plan)
        files = {
            "plan.json": json.dumps(plan.to_dict(), indent=2) + "\n",
            "EVIDENCE.json": json.dumps(evidence, indent=2) + "\n",
            "EVIDENCE.md": self.evidence_markdown(evidence),
            "DIFF_SUMMARY.md": self.diff_summary(plan, before, after, changes),
        }
        written: list[str] = []
        for name, content in files.items():
            path = repo_dir / name
            path.write_text(content, encoding="utf-8")
            written.append(str(path))
        self.audit.record(
            "lifecycle.write_reports",
            status="pass",
            path=repo_dir,
            inputs={"dry_run": dry_run},
            outputs={"files": written},
            dry_run=dry_run,
            detail="reports are local artifacts; nothing is published by the runner",
        )
        return {"plan": plan.to_dict(), "evidence": evidence, "files": written}
