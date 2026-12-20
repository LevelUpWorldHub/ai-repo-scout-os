"""Command-line interface for AI Repo Scout OS."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ai_repo_scout import __version__
from ai_repo_scout.audit import AuditLog, iso_pacific, iso_utc
from ai_repo_scout.discovery import DiscoveryEngine, GitHubClient, GitHubError, resolve_token
from ai_repo_scout.license_gate import classify_license
from ai_repo_scout.lifecycle import LifecycleRunner, LifecycleTarget
from ai_repo_scout.memory_packs import (
    MemoryPackValidationError,
    build_memory_pack,
    dedupe_packs,
    validate_memory_pack,
    write_packs,
)
from ai_repo_scout.models import RepoCandidate
from ai_repo_scout.ranking import CLUSTER_LABELS, CLUSTERS, cluster_counts, rank_candidates
from ai_repo_scout.seals import Seals, SealViolationError
from ai_repo_scout.sources.multi_platform import merge_platforms, normalize_finds


def _load_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def top20_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# AI Repo Scout OS - Top ranked AI/ML repositories",
        "",
        f"Generated: {report['generated_at_pt']} (Pacific) / {report['generated_at']}",
        "",
        "Positioning: the definitive curated source for learning AI innovation with Grok.",
        "",
        "| # | Repository | Cluster | Score | Stars | Forks | License | License status | Platform |",
        "| ---: | --- | --- | ---: | ---: | ---: | --- | --- | --- |",
    ]
    for entry in report["entries"]:
        lines.append(
            f"| {entry['rank']} | [{entry['repo_full_name']}]({entry['source_url']}) | "
            f"{entry['cluster']} | {entry['composite_score']} | {entry['stars']} | {entry['forks']} | "
            f"{entry['license_spdx'] or 'none'} | {entry['license_status']} | {entry['source_platform']} |"
        )
    lines.extend(["", "## Cluster balance", ""])
    for cluster, count in report["cluster_counts"].items():
        lines.append(f"- {cluster}: {count}")
    lines.append("")
    return "\n".join(lines)


def cmd_scan(args: argparse.Namespace, seals: Seals, audit: AuditLog) -> int:
    out = Path(args.output)
    platform_finds = []
    if args.platform_finds:
        raw = _load_json(args.platform_finds)
        platform_finds = normalize_finds(raw if isinstance(raw, list) else raw.get("finds", []))

    if args.candidates:
        raw_candidates = _load_json(args.candidates)
        items = raw_candidates if isinstance(raw_candidates, list) else raw_candidates.get("candidates", [])
        candidates = [RepoCandidate.from_dict(item) for item in items]
        discovery_meta: dict[str, Any] = {"mode": "candidates_file", "source": str(args.candidates)}
        audit.record(
            "discovery.load_candidates",
            status="pass",
            path=args.candidates,
            outputs={"candidates": len(candidates)},
            dry_run=args.dry_run,
        )
        by_name = {c.full_name.lower(): c for c in candidates}
        for find in platform_finds:
            if find.github_full_name and find.github_full_name.lower() in by_name:
                cand = by_name[find.github_full_name.lower()]
                if find.source_platform != "github":
                    cand.source_platform = find.source_platform
                channel = f"platform:{find.source_platform}"
                if channel not in cand.discovery_channels:
                    cand.discovery_channels.append(channel)
    else:
        token = resolve_token()
        client = GitHubClient(token=token)
        engine = DiscoveryEngine(
            client,
            per_query=args.per_query,
            enrich_limit=args.enrich_limit,
            min_stars=args.min_stars,
        )
        try:
            result = engine.run(platform_finds=platform_finds, curated=not args.no_curated, enrich=not args.no_enrich)
        except GitHubError as exc:
            audit.record(
                "discovery.live_scan",
                status="fail",
                path="https://api.github.com",
                detail=str(exc),
                dry_run=args.dry_run,
            )
            print(f"live discovery failed: {exc}", file=sys.stderr)
            return 2
        candidates = result.candidates
        discovery_meta = {
            "mode": "live_github_api",
            "authenticated": result.authenticated,
            "requests_made": result.requests_made,
            "errors": result.errors,
        }
        audit.record(
            "discovery.live_scan",
            status="pass" if candidates else "fail",
            path="https://api.github.com",
            inputs={"clusters": list(CLUSTERS), "authenticated": result.authenticated},
            outputs={"candidates": len(candidates), "errors": result.errors, "requests": result.requests_made},
            dry_run=args.dry_run,
        )
        if not candidates:
            print("discovery produced no candidates", file=sys.stderr)
            return 2

    ranked = rank_candidates(candidates, top_n=args.top)
    counts = cluster_counts(ranked)
    audit.record(
        "ranking.rank_candidates",
        status="pass",
        inputs={"candidates": len(candidates), "top": args.top},
        outputs={"selected": len(ranked), "cluster_counts": counts},
        dry_run=args.dry_run,
    )
    generated_at = iso_utc()
    entries: list[dict[str, Any]] = []
    packs: list[dict[str, Any]] = []
    for item in ranked:
        pack = build_memory_pack(item, generated_at=generated_at)
        packs.append(pack)
        entry = item.to_dict()
        entry["repo_full_name"] = entry.pop("full_name")
        for key in (
            "reasoning_pattern",
            "modality",
            "source_platform",
            "agent_paradigm",
            "tool_use_pattern",
            "grok_learning_path",
            "category",
        ):
            entry[key] = pack[key]
        entry["memory_pack_id"] = pack["pack_id"]
        entries.append(entry)

    known: list[str] = []
    hash_index = out / "memory_packs" / "content_hashes.json"
    if hash_index.exists():
        known = [str(h) for h in _load_json(hash_index)]
    unique, duplicates = dedupe_packs(packs, known)
    audit.record(
        "memory_packs.generate_and_dedupe",
        status="pass",
        path=out / "memory_packs",
        inputs={"packs": len(packs), "known_hashes": len(known)},
        outputs={"unique": len(unique), "duplicates": len(duplicates)},
        dry_run=args.dry_run,
    )

    report = {
        "generated_at": generated_at,
        "generated_at_pt": iso_pacific(),
        "dry_run": args.dry_run,
        "mode": seals.default_mode,
        "discovery": discovery_meta,
        "scoring": {
            "scale": "0-100",
            "stars": "25 * log10(1+stars)/log10(200001), capped",
            "forks": "15 * log10(1+forks)/log10(50001), capped",
            "commit_velocity": "20 * (0.6*log10(1+commits_30d)/log10(501) + 0.4*log10(1+commits_90d)/log10(1501)); push-recency fallback",
            "license_health": "15 permissive; 6 copyleft review; 3 unknown/blocked",
            "maintainer_activity": "15 * max(0, 1 - days_since_last_commit/365); 0 if archived",
            "cluster_weight": "10 for every cluster (six equal-weight clusters)",
            "selection": "equal quota per cluster, shortfall filled by best remaining",
        },
        "cluster_counts": counts,
        "platform_cross_reference": merge_platforms(platform_finds),
        "entries": entries,
    }
    _write_json(out / "top.json", report)
    (out / "top.md").write_text(top20_markdown(report), encoding="utf-8")
    write_packs(unique, out / "memory_packs")
    _write_json(hash_index, sorted(set(known) | {p["content_sha256"] for p in unique}))
    _write_json(out / "candidates.json", [c.to_dict() for c in candidates])

    print(top20_markdown(report))
    print(f"memory packs: {len(unique)} unique, {len(duplicates)} duplicates skipped")
    print(f"artifacts written to: {out}")
    return 0


def cmd_packs(args: argparse.Namespace, audit: AuditLog) -> int:
    data = _load_json(args.input)
    if isinstance(data, dict) and "memory_packs" in data:
        packs = data["memory_packs"]
    elif isinstance(data, dict) and "pack_id" in data:
        packs = [data]
    else:
        packs = data
    if isinstance(data, dict) and "entries" in data:
        packs = []
        for entry in data["entries"]:
            candidate = RepoCandidate.from_dict(
                {**entry, "full_name": entry.get("full_name") or entry.get("repo_full_name")}
            )
            candidate.full_name = str(entry.get("repo_full_name", candidate.full_name))
            ranked = rank_candidates([candidate], top_n=1, balance=False)[0]
            if entry.get("cluster") in CLUSTERS:
                ranked.cluster = str(entry["cluster"])
                ranked.category = CLUSTER_LABELS[ranked.cluster]
            ranked.rank = int(entry.get("rank", ranked.rank))
            packs.append(build_memory_pack(ranked))
    errors = 0
    for pack in packs:
        try:
            validate_memory_pack(pack)
        except MemoryPackValidationError as exc:
            errors += 1
            name = pack.get("repo_full_name", "?") if isinstance(pack, dict) else "?"
            print(f"INVALID {name}: {exc}", file=sys.stderr)
    unique, duplicates = dedupe_packs(packs)
    audit.record(
        "memory_packs.validate",
        status="pass" if errors == 0 else "fail",
        path=args.input,
        outputs={"packs": len(packs), "invalid": errors, "duplicates": len(duplicates)},
    )
    if args.output:
        write_packs(unique, args.output)
    print(f"packs={len(packs)} invalid={errors} unique={len(unique)} duplicates={len(duplicates)}")
    return 0 if errors == 0 else 1


def cmd_lifecycle(args: argparse.Namespace, seals: Seals, audit: AuditLog) -> int:
    data = _load_json(args.target)
    targets = data if isinstance(data, list) else data.get("targets", [data])
    runner = LifecycleRunner(seals=seals, audit=audit)
    dry_run = not args.execute
    results = []
    for raw in targets:
        target = LifecycleTarget.from_dict(raw)
        if args.new_name and len(targets) == 1:
            target.new_name = args.new_name
        results.append(runner.run(target, Path(args.output), dry_run=dry_run))
    print(json.dumps([r["plan"] for r in results], indent=2))
    return 0


def cmd_license(args: argparse.Namespace) -> int:
    for spdx in args.spdx:
        value = None if spdx.lower() in {"none", "null"} else spdx
        print(f"{spdx}\t{classify_license(value).value}")
    return 0


def cmd_seals(args: argparse.Namespace, seals: Seals, audit: AuditLog) -> int:
    print(json.dumps(seals.to_dict(), indent=2))
    checks: list[tuple[str, Any]] = []
    if args.check_spend is not None:
        checks.append(("spend", lambda: seals.check_spend(args.check_spend)))
    if args.check_post is not None:
        checks.append(("post", lambda: seals.check_external_post(args.check_post, args.action)))
    if args.check_push is not None:
        checks.append(("push", lambda: seals.check_push(args.check_push, force=args.force)))
    failed = False
    for name, check in checks:
        try:
            check()
            print(f"{name}: allowed")
            audit.record(f"seals.check_{name}", status="pass")
        except SealViolationError as exc:
            failed = True
            print(f"{name}: BLOCKED - {exc}")
            audit.record(f"seals.check_{name}", status="blocked", detail=str(exc))
    return 3 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-repo-scout",
        description="AI Repo Scout OS: six-cluster AI/ML discovery, Grok-tutor memory packs, license gate, seals and lifecycle planning.",
    )
    parser.add_argument("--version", action="version", version=f"ai-repo-scout {__version__}")
    parser.add_argument("--seals", default=None, help="path to a seals JSON config (defaults to packaged config)")
    parser.add_argument("--audit-log", default=None, help="path to a JSONL audit log to append to")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="discover, rank and generate memory packs")
    scan.add_argument("--dry-run", action="store_true", default=True, help="Inform-only mode (default)")
    scan.add_argument("--output", default="artifacts", help="artifact output directory")
    scan.add_argument("--top", type=int, default=20)
    scan.add_argument("--candidates", default=None, help="offline candidates JSON instead of live GitHub API")
    scan.add_argument("--platform-finds", default=None, help="JSON list of multi-platform finds to cross-reference")
    scan.add_argument("--per-query", type=int, default=20)
    scan.add_argument("--enrich-limit", type=int, default=60)
    scan.add_argument("--min-stars", type=int, default=500)
    scan.add_argument("--no-curated", action="store_true")
    scan.add_argument("--no-enrich", action="store_true")

    packs = sub.add_parser("packs", help="validate memory packs (or build them from a top.json report)")
    packs.add_argument("--input", required=True)
    packs.add_argument("--output", default=None)

    life = sub.add_parser("lifecycle", help="plan the 7-step autopilot lifecycle (dry-run by default)")
    life.add_argument("--target", required=True, help="JSON target or list of targets")
    life.add_argument("--output", default="artifacts/lifecycle")
    life.add_argument("--new-name", default=None)
    life.add_argument("--execute", action="store_true", help="mark the plan as non-dry-run (still never publishes)")

    lic = sub.add_parser("license", help="classify license SPDX identifiers")
    lic.add_argument("spdx", nargs="+")

    seal = sub.add_parser("seals", help="show seals and optionally check an action")
    seal.add_argument("--check-spend", type=float, default=None)
    seal.add_argument("--check-post", default=None)
    seal.add_argument("--action", default="post")
    seal.add_argument("--check-push", default=None)
    seal.add_argument("--force", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        seals = Seals.load(args.seals)
        audit = AuditLog(path=Path(args.audit_log) if args.audit_log else None)
        if args.command == "scan":
            return cmd_scan(args, seals, audit)
        if args.command == "packs":
            return cmd_packs(args, audit)
        if args.command == "lifecycle":
            return cmd_lifecycle(args, seals, audit)
        if args.command == "license":
            return cmd_license(args)
        if args.command == "seals":
            return cmd_seals(args, seals, audit)
    except SealViolationError as exc:
        print(f"SEAL VIOLATION: {exc}", file=sys.stderr)
        return 3
    parser.error(f"unknown command {args.command}")
    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
