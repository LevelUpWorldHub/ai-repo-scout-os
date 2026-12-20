from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai_repo_scout.memory_packs import (
    LEARNING_PATH_FIELDS,
    REQUIRED_FIELDS,
    MemoryPackValidationError,
    build_memory_pack,
    content_hash,
    dedupe_packs,
    pack_to_markdown,
    validate_memory_pack,
    write_packs,
)
from ai_repo_scout.models import RepoCandidate
from ai_repo_scout.ranking import rank_candidates
from conftest import make_candidate


def _pack(name: str = "rasbt/reasoning-from-scratch", **kwargs: object) -> dict[str, object]:
    cand = make_candidate(name, description="reasoning llm chain-of-thought", license_spdx="Apache-2.0", **kwargs)  # type: ignore[arg-type]
    ranked = rank_candidates([cand], top_n=1)[0]
    return build_memory_pack(ranked, generated_at="2026-12-20T00:00:00Z")


def test_pack_contains_all_required_fields_and_validates() -> None:
    pack = _pack()
    for field in REQUIRED_FIELDS:
        assert field in pack
    validate_memory_pack(pack)
    for field in LEARNING_PATH_FIELDS:
        assert pack["grok_learning_path"][field]  # type: ignore[index]
    assert pack["license_status"] == "permissive_approved"
    assert pack["cluster"] == "reasoning_deep_thought"
    assert pack["category"] == "reasoning_systems"


def test_agent_pack_fields() -> None:
    cand = make_candidate("huggingface/smolagents", description="agents that write code", license_spdx="Apache-2.0")
    pack = build_memory_pack(rank_candidates([cand], top_n=1)[0])
    assert pack["cluster"] == "ai_agents_automation"
    assert pack["agent_paradigm"] == "single-agent-loop"
    assert pack["tool_use_pattern"] == "code-as-action"
    guide = pack["grok_learning_path"]["build_and_wire_guide"]
    assert any("Wire" in step or "loop" in step for step in guide)


def test_browser_agent_inference() -> None:
    cand = make_candidate("x/webnav", description="browser automation agent using playwright", topics=["agents"])
    pack = build_memory_pack(rank_candidates([cand], top_n=1)[0])
    assert pack["agent_paradigm"] == "browser-agent"


def test_content_hash_ignores_identity_and_timestamp() -> None:
    a = _pack()
    b = dict(a)
    b["generated_at"] = "2030-01-01T00:00:00Z"
    b["pack_id"] = "other"
    assert content_hash(a) == content_hash(b)
    c = dict(a)
    c["stars"] = int(a["stars"]) + 1  # type: ignore[call-overload]
    assert content_hash(a) != content_hash(c)


def test_dedupe_by_content_hash() -> None:
    a = _pack()
    b = dict(a)
    unique, dups = dedupe_packs([a, b], known_hashes=[])
    assert len(unique) == 1 and len(dups) == 1
    unique2, dups2 = dedupe_packs([a], known_hashes=[str(a["content_sha256"])])
    assert unique2 == [] and len(dups2) == 1


def test_validation_detects_missing_and_tampering() -> None:
    pack = _pack()
    missing = dict(pack)
    del missing["reasoning_pattern"]
    with pytest.raises(MemoryPackValidationError):
        validate_memory_pack(missing)
    tampered = dict(pack)
    tampered["stars"] = 1
    with pytest.raises(MemoryPackValidationError, match="does not match"):
        validate_memory_pack(tampered)
    bad_enum = dict(pack)
    bad_enum["agent_paradigm"] = "swarm"
    bad_enum["content_sha256"] = content_hash(bad_enum)
    with pytest.raises(MemoryPackValidationError, match="agent_paradigm"):
        validate_memory_pack(bad_enum)


def test_license_status_propagates_copyleft() -> None:
    cand = make_candidate("ultralytics/ultralytics", description="computer vision yolo", license_spdx="AGPL-3.0")
    pack = build_memory_pack(rank_candidates([cand], top_n=1)[0])
    assert pack["license_status"] == "copyleft_review_required"


def test_markdown_and_write(tmp_path: Path) -> None:
    pack = _pack()
    md = pack_to_markdown(pack)
    assert "Grok learning path" in md
    assert "reasoning_pattern" in md
    written = write_packs([pack], tmp_path)
    assert len(written) == 3
    loaded = json.loads((tmp_path / "rasbt--reasoning-from-scratch.json").read_text(encoding="utf-8"))
    validate_memory_pack(loaded)


def test_snapshot_packs_all_valid(snapshot_candidates: list[RepoCandidate]) -> None:
    for ranked in rank_candidates(snapshot_candidates, top_n=20):
        validate_memory_pack(build_memory_pack(ranked))
