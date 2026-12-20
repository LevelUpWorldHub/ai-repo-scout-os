"""Memory-pack generation pipeline.

Converts ranked repositories into structured, evidence-linked, Grok-tutor memory packs
(JSON + Markdown) with SHA-256 content-hash deduplication.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ai_repo_scout.audit import iso_utc
from ai_repo_scout.license_gate import classify_license, normalize_spdx
from ai_repo_scout.models import RankedRepo
from ai_repo_scout.ranking import CLUSTERS

CATEGORIES: tuple[str, ...] = (
    "llm_architectures",
    "deep_learning_frameworks",
    "training_techniques",
    "inference_optimizations",
    "datasets",
    "reasoning_systems",
    "computer_vision",
    "general_ai_research",
    "ai_agents_automation",
)

AGENT_PARADIGMS: frozenset[str] = frozenset(
    {"multi-agent", "single-agent-loop", "computer-use", "browser-agent", "build-agent", "none"}
)
TOOL_USE_PATTERNS: frozenset[str] = frozenset(
    {"function-calling", "ReAct", "code-as-action", "vision-to-action", "hybrid", "none"}
)
LICENSE_STATUSES: frozenset[str] = frozenset({"permissive_approved", "copyleft_review_required", "unknown_blocked"})
LEARNING_PATH_FIELDS: tuple[str, ...] = (
    "prerequisites",
    "core_intuition",
    "architecture_walkthrough",
    "build_and_wire_guide",
    "grok_tutor_prompts",
    "common_pitfalls",
    "next_steps",
)
REQUIRED_FIELDS: tuple[str, ...] = (
    "pack_id",
    "content_sha256",
    "generated_at",
    "repo_full_name",
    "source_url",
    "stars",
    "forks",
    "last_commit_date",
    "license_spdx",
    "license_status",
    "cluster",
    "category",
    "reasoning_pattern",
    "modality",
    "source_platform",
    "agent_paradigm",
    "tool_use_pattern",
    "grok_learning_path",
    "evidence_links",
)
HASH_EXCLUDED_FIELDS: frozenset[str] = frozenset({"pack_id", "content_sha256", "generated_at"})

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class MemoryPackValidationError(ValueError):
    """Raised when a memory pack violates the schema."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass(frozen=True)
class RepoProfile:
    """Curated technique annotations for well-known repositories."""

    category: str
    reasoning_pattern: str
    modality: str
    agent_paradigm: str = "none"
    tool_use_pattern: str = "none"
    summary: str = ""
    components: tuple[str, ...] = field(default_factory=tuple)


# Curated profiles. Repositories not listed fall back to deterministic cluster heuristics.
KNOWN_PROFILES: dict[str, RepoProfile] = {
    "rasbt/reasoning-from-scratch": RepoProfile(
        "reasoning_systems",
        "chain-of-thought with self-consistency voting, self-refinement, inference-time scaling, RL with verifiable rewards (GRPO) and distillation",
        "text",
        summary="Build a reasoning LLM from scratch in plain PyTorch on top of a Qwen3 base model.",
        components=(
            "qwen3 base model",
            "MATH-500 evaluation",
            "self_consistency_vote",
            "self_refinement_loop",
            "compute_grpo_loss",
        ),
    ),
    "princeton-nlp/tree-of-thought-llm": RepoProfile(
        "reasoning_systems",
        "tree-of-thought: deliberate search over intermediate thoughts with generate/evaluate/select steps (BFS/DFS)",
        "text",
        summary="Official Tree of Thoughts implementation for Game of 24, Creative Writing and Crosswords.",
    ),
    "deepseek-ai/deepseek-r1": RepoProfile(
        "reasoning_systems",
        "reinforcement learning for reasoning (GRPO) producing long chain-of-thought with self-verification and reflection",
        "text",
    ),
    "lucidrains/vit-pytorch": RepoProfile(
        "computer_vision",
        "vision transformer: patch embeddings plus self-attention, with variants (Simple ViT, CaiT, CvT, DINO, MAE)",
        "vision",
    ),
    "huggingface/smolagents": RepoProfile(
        "ai_agents_automation",
        "ReAct-style agent loop where the model writes Python code as its actions (code agents) or emits JSON tool calls",
        "text+vision",
        "single-agent-loop",
        "code-as-action",
    ),
    "browser-use/browser-use": RepoProfile(
        "ai_agents_automation",
        "observe-think-act browser loop: serialize DOM/screenshot state, plan, execute Playwright actions",
        "text+vision",
        "browser-agent",
        "hybrid",
    ),
    "microsoft/autogen": RepoProfile(
        "ai_agents_automation",
        "multi-agent conversation: agents exchange messages and call tools until a termination condition",
        "text",
        "multi-agent",
        "function-calling",
    ),
    "crewaiinc/crewai": RepoProfile(
        "ai_agents_automation",
        "role-based multi-agent orchestration with sequential or hierarchical task delegation",
        "text",
        "multi-agent",
        "function-calling",
    ),
    "langchain-ai/langgraph": RepoProfile(
        "ai_agents_automation",
        "stateful agent graphs: nodes, edges and cycles implementing ReAct and multi-agent workflows",
        "text",
        "multi-agent",
        "function-calling",
    ),
    "huggingface/transformers": RepoProfile(
        "llm_architectures",
        "transformer encoder/decoder architectures with attention, tokenization and generation strategies",
        "text+vision+audio",
    ),
    "pytorch/pytorch": RepoProfile(
        "deep_learning_frameworks",
        "dynamic computational graphs with reverse-mode automatic differentiation",
        "general",
    ),
    "tensorflow/tensorflow": RepoProfile(
        "deep_learning_frameworks",
        "computational-graph and eager tensor execution with automatic differentiation",
        "general",
    ),
    "scikit-learn/scikit-learn": RepoProfile(
        "general_ai_research",
        "classical supervised/unsupervised learning via the fit/predict/transform estimator API",
        "tabular",
    ),
    "vllm-project/vllm": RepoProfile(
        "inference_optimizations",
        "PagedAttention KV-cache management with continuous batching for high-throughput LLM serving",
        "text",
    ),
    "ggml-org/llama.cpp": RepoProfile(
        "inference_optimizations",
        "quantized tensor inference (GGUF) on CPUs and consumer GPUs",
        "text",
    ),
    "karpathy/nanogpt": RepoProfile(
        "llm_architectures",
        "minimal GPT decoder-only transformer trained with next-token prediction",
        "text",
    ),
}

_CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("datasets", ("dataset", "datasets", "corpus")),
    ("inference_optimizations", ("inference", "serving", "quantiz", "kv-cache", "gguf", "throughput")),
    ("training_techniques", ("fine-tun", "lora", "rlhf", "pretrain", "training")),
)

_CLUSTER_DEFAULTS: dict[str, tuple[str, str, str]] = {
    # cluster: (category, reasoning_pattern, modality)
    "ai_ml_fundamentals": (
        "general_ai_research",
        "foundational machine-learning workflow: data preparation, model fitting, evaluation and generalization",
        "tabular",
    ),
    "deep_learning_architectures": (
        "deep_learning_frameworks",
        "layered neural-network architectures trained by backpropagation through differentiable computation graphs",
        "general",
    ),
    "reasoning_deep_thought": (
        "reasoning_systems",
        "multi-step reasoning: chain-of-thought, search over thoughts, self-reflection and test-time compute",
        "text",
    ),
    "llms_nlp": (
        "llm_architectures",
        "transformer language modeling with attention, tokenization and autoregressive generation",
        "text",
    ),
    "computer_vision": (
        "computer_vision",
        "visual representation learning: convolutional or transformer encoders mapping pixels to features",
        "vision",
    ),
    "ai_agents_automation": (
        "ai_agents_automation",
        "agentic loop: observe, reason, call tools or emit actions, and iterate on feedback until the goal is met",
        "text",
    ),
}

_AGENT_RULES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("browser", "playwright", "web navigation", "selenium", "web agent"), "browser-agent", "hybrid"),
    (("computer use", "computer-use", "gui", "screen", "desktop", "os-level"), "computer-use", "vision-to-action"),
    (("multi-agent", "crew", "swarm", "orchestration", "autogen", "team of agents"), "multi-agent", "function-calling"),
    (("ci/cd", "ci-cd", "build agent", "devops", "continuous integration"), "build-agent", "code-as-action"),
    (("coding agent", "swe", "code agent", "software engineer", "aider"), "single-agent-loop", "code-as-action"),
)


def _text(ranked: RankedRepo) -> str:
    c = ranked.candidate
    return " ".join([c.full_name, c.description, " ".join(c.topics)]).lower()


def infer_agent_fields(ranked: RankedRepo) -> tuple[str, str]:
    if ranked.cluster != "ai_agents_automation":
        return "none", "none"
    text = _text(ranked)
    for needles, paradigm, tool in _AGENT_RULES:
        if any(n in text for n in needles):
            return paradigm, tool
    return "single-agent-loop", "ReAct"


def infer_category(ranked: RankedRepo, default: str) -> str:
    if ranked.cluster in {"ai_agents_automation", "reasoning_deep_thought", "computer_vision"}:
        return default
    text = _text(ranked)
    for category, needles in _CATEGORY_KEYWORDS:
        if any(n in text for n in needles):
            return category
    return default


def _learning_path(
    ranked: RankedRepo,
    profile: RepoProfile | None,
    reasoning_pattern: str,
    agent_paradigm: str,
    tool_use_pattern: str,
) -> dict[str, Any]:
    name = ranked.candidate.full_name
    label = ranked.category
    summary = (
        profile.summary
        if profile and profile.summary
        else (ranked.candidate.description or f"{name} is a project in {label}.")
    )
    components = (
        list(profile.components)
        if profile and profile.components
        else [
            "README and documentation",
            "core library / model source",
            "examples or notebooks",
            "tests and CI workflows",
        ]
    )
    is_agent = agent_paradigm != "none"
    build_guide: list[str]
    if is_agent:
        build_guide = [
            f"Step 1 - Define the goal and tools: list the tools the {agent_paradigm} needs and give each a typed schema.",
            f"Step 2 - Implement the loop: observe state, ask the model for the next step, execute it via {tool_use_pattern}, append the result.",
            "Step 3 - Add guardrails: step/time limits, allowlisted tools, dry-run mode and human approval for side effects.",
            "Step 4 - Wire memory and logging: persist the trajectory (inputs, tool calls, outputs) for replay and evaluation.",
            "Step 5 - Evaluate: run a fixed task suite, measure success rate, steps and cost, and iterate on prompts and tools.",
        ]
    else:
        build_guide = [
            f"Step 1 - Set up: clone {name}, create a virtual environment and install the documented dependencies.",
            "Step 2 - Run the smallest example end to end and inspect inputs, intermediate outputs and results.",
            f"Step 3 - Rebuild the core idea in miniature yourself: {reasoning_pattern}.",
            "Step 4 - Change one variable (data, depth, decoding strategy) and measure the effect.",
            "Step 5 - Explain the result back to Grok in your own words and ask it to challenge your explanation.",
        ]
    return {
        "prerequisites": [
            "Python fundamentals (functions, classes, virtual environments)",
            "Python functions and JSON/HTTP APIs" if is_agent else "Basic linear algebra and probability",
            f"Orientation in {label}",
        ],
        "core_intuition": f"{summary} Core technique: {reasoning_pattern}.",
        "architecture_walkthrough": [f"Inspect: {c}" for c in components],
        "build_and_wire_guide": build_guide,
        "grok_tutor_prompts": [
            f"Act as my tutor: explain the core idea of {name} from zero, using one concrete worked example.",
            f"Walk me through the source of {name} and point to the files that implement: {reasoning_pattern}.",
            f"Quiz me with five questions on {label} as implemented in {name}, then grade my answers.",
        ],
        "common_pitfalls": [
            "Skipping the README/setup and misreading version-specific APIs",
            "Confusing benchmark numbers across different datasets or evaluation settings",
            "Treating generated explanations as evidence without checking the linked source",
        ],
        "next_steps": [
            f"Read the license and evidence links for {name}",
            "Compare with the other top-ranked repositories in the same cluster",
            "Build a small derivative experiment and document what changed",
        ],
    }


def content_hash(pack: dict[str, Any]) -> str:
    """SHA-256 over the canonical JSON of the pack excluding identity/timestamp fields."""
    payload = {k: v for k, v in pack.items() if k not in HASH_EXCLUDED_FIELDS}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _profile_for(full_name: str) -> RepoProfile | None:
    return KNOWN_PROFILES.get(full_name.lower())


def build_memory_pack(ranked: RankedRepo, generated_at: str | None = None) -> dict[str, Any]:
    cand = ranked.candidate
    profile = _profile_for(cand.full_name)
    default_category, default_pattern, default_modality = _CLUSTER_DEFAULTS[ranked.cluster]
    if profile:
        category = profile.category
        reasoning_pattern = profile.reasoning_pattern
        modality = profile.modality
        agent_paradigm, tool_use_pattern = profile.agent_paradigm, profile.tool_use_pattern
        if ranked.cluster == "ai_agents_automation" and agent_paradigm == "none":
            agent_paradigm, tool_use_pattern = infer_agent_fields(ranked)
    else:
        category = infer_category(ranked, default_category)
        reasoning_pattern = default_pattern
        modality = default_modality
        agent_paradigm, tool_use_pattern = infer_agent_fields(ranked)
    evidence = list(cand.evidence_links) or [cand.source_url]
    if cand.source_url not in evidence:
        evidence.insert(0, cand.source_url)
    license_link = f"{cand.source_url}/blob/HEAD/LICENSE"
    if license_link not in evidence:
        evidence.append(license_link)
    pack: dict[str, Any] = {
        "repo_full_name": cand.full_name,
        "source_url": cand.source_url,
        "stars": int(cand.stars),
        "forks": int(cand.forks),
        "last_commit_date": cand.last_commit_date or cand.pushed_at or "",
        "last_commit_sha": cand.last_commit_sha,
        "license_spdx": normalize_spdx(cand.license_spdx),
        "license_status": classify_license(cand.license_spdx).value,
        "cluster": ranked.cluster,
        "category": category,
        "rank": ranked.rank,
        "composite_score": ranked.score,
        "score_breakdown": ranked.breakdown,
        "description": cand.description,
        "reasoning_pattern": reasoning_pattern,
        "modality": modality,
        "source_platform": cand.source_platform or "github",
        "discovery_channels": list(cand.discovery_channels),
        "agent_paradigm": agent_paradigm,
        "tool_use_pattern": tool_use_pattern,
        "grok_learning_path": _learning_path(ranked, profile, reasoning_pattern, agent_paradigm, tool_use_pattern),
        "evidence_links": evidence,
    }
    digest = content_hash(pack)
    pack["content_sha256"] = digest
    pack["pack_id"] = "mp-" + cand.full_name.lower().replace("/", "--") + "-" + digest[:12]
    pack["generated_at"] = generated_at or iso_utc()
    validate_memory_pack(pack)
    return pack


def validate_memory_pack(pack: dict[str, Any]) -> None:
    errors: list[str] = []
    for name in REQUIRED_FIELDS:
        if name not in pack:
            errors.append(f"missing field: {name}")
    if errors:
        raise MemoryPackValidationError(errors)
    for name in (
        "pack_id",
        "repo_full_name",
        "source_url",
        "reasoning_pattern",
        "modality",
        "source_platform",
        "generated_at",
        "last_commit_date",
    ):
        if not isinstance(pack[name], str):
            errors.append(f"{name} must be a string")
    if not str(pack["source_url"]).startswith("https://github.com/"):
        errors.append("source_url must be a canonical https://github.com/ URL")
    for name in ("stars", "forks"):
        value = pack[name]
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            errors.append(f"{name} must be a non-negative integer")
    digest = pack["content_sha256"]
    if not isinstance(digest, str) or not _SHA256.match(digest):
        errors.append("content_sha256 must be a lowercase hex SHA-256 digest")
    elif digest != content_hash(pack):
        errors.append("content_sha256 does not match pack content")
    if pack["license_status"] not in LICENSE_STATUSES:
        errors.append(f"invalid license_status: {pack['license_status']}")
    if pack["license_spdx"] is not None and not isinstance(pack["license_spdx"], str):
        errors.append("license_spdx must be a string or null")
    if pack["cluster"] not in CLUSTERS:
        errors.append(f"invalid cluster: {pack['cluster']}")
    if pack["category"] not in CATEGORIES:
        errors.append(f"invalid category: {pack['category']}")
    if pack["agent_paradigm"] not in AGENT_PARADIGMS:
        errors.append(f"invalid agent_paradigm: {pack['agent_paradigm']}")
    if pack["tool_use_pattern"] not in TOOL_USE_PATTERNS:
        errors.append(f"invalid tool_use_pattern: {pack['tool_use_pattern']}")
    path = pack["grok_learning_path"]
    if not isinstance(path, dict):
        errors.append("grok_learning_path must be an object")
    else:
        for key in LEARNING_PATH_FIELDS:
            if not path.get(key):
                errors.append(f"grok_learning_path missing or empty: {key}")
        if "core_intuition" in path and not isinstance(path["core_intuition"], str):
            errors.append("grok_learning_path.core_intuition must be a string")
    links = pack["evidence_links"]
    if not isinstance(links, list) or not links or not all(isinstance(x, str) for x in links):
        errors.append("evidence_links must be a non-empty list of strings")
    if errors:
        raise MemoryPackValidationError(errors)


def dedupe_packs(
    packs: Iterable[dict[str, Any]], known_hashes: Iterable[str] = ()
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split packs into (unique, duplicates) by content_sha256, honoring previously seen hashes."""
    seen = set(known_hashes)
    unique: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    for pack in packs:
        digest = str(pack["content_sha256"])
        if digest in seen:
            duplicates.append(pack)
            continue
        seen.add(digest)
        unique.append(pack)
    return unique, duplicates


_TITLES: dict[str, str] = {
    "prerequisites": "Prerequisites",
    "core_intuition": "Core intuition",
    "architecture_walkthrough": "Architecture walkthrough",
    "build_and_wire_guide": "Build and wire guide",
    "grok_tutor_prompts": "Grok tutor prompts",
    "common_pitfalls": "Common pitfalls",
    "next_steps": "Next steps",
}


def _code(value: object) -> str:
    return chr(96) + str(value) + chr(96)


def pack_to_markdown(pack: dict[str, Any]) -> str:
    path = pack["grok_learning_path"]
    lines = [
        f"# Memory Pack: {pack['repo_full_name']}",
        "",
        f"- Pack ID: {_code(pack['pack_id'])}",
        f"- Content SHA-256: {_code(pack['content_sha256'])}",
        f"- Generated at: {pack['generated_at']}",
        f"- Source: {pack['source_url']}",
        f"- Stars: {pack['stars']} | Forks: {pack['forks']} | Last commit: {pack['last_commit_date']}",
        f"- License: {pack['license_spdx'] or 'none detected'} ({pack['license_status']})",
        f"- Cluster: {_code(pack['cluster'])} | Category: {_code(pack['category'])}",
        f"- Rank: {pack.get('rank', 'n/a')} | Composite score: {pack.get('composite_score', 'n/a')}",
        "",
        "## Technique profile",
        "",
        f"- **reasoning_pattern:** {pack['reasoning_pattern']}",
        f"- **modality:** {pack['modality']}",
        f"- **source_platform:** {pack['source_platform']}",
        f"- **agent_paradigm:** {pack['agent_paradigm']}",
        f"- **tool_use_pattern:** {pack['tool_use_pattern']}",
        "",
        "## Grok learning path",
        "",
    ]
    for key in LEARNING_PATH_FIELDS:
        lines.extend([f"### {_TITLES[key]}", ""])
        value = path[key]
        if isinstance(value, list):
            lines.extend(f"- {item}" for item in value)
        else:
            lines.append(str(value))
        lines.append("")
    lines.extend(["## Evidence", ""])
    lines.extend(f"- {link}" for link in pack["evidence_links"])
    lines.append("")
    return "\n".join(lines)


def write_packs(packs: Iterable[dict[str, Any]], out_dir: str | Path) -> list[Path]:
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    index: list[dict[str, Any]] = []
    for pack in packs:
        stem = pack["repo_full_name"].lower().replace("/", "--")
        json_path = target / f"{stem}.json"
        md_path = target / f"{stem}.md"
        json_path.write_text(json.dumps(pack, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        md_path.write_text(pack_to_markdown(pack), encoding="utf-8")
        written.extend([json_path, md_path])
        index.append(
            {
                "pack_id": pack["pack_id"],
                "repo_full_name": pack["repo_full_name"],
                "content_sha256": pack["content_sha256"],
                "json": json_path.name,
                "markdown": md_path.name,
            }
        )
    index_path = target / "index.json"
    index_path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    written.append(index_path)
    return written
