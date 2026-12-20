"""Transparent 0-100 composite ranking across six equal-weight clusters.

Score = stars (25, log) + forks (15, log) + commit velocity (20) + license health (15)
      + maintainer activity (15) + cluster weight (10, identical for all six clusters).
The top-N list is balanced so each cluster receives an equal share of slots.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from datetime import UTC, datetime

from ai_repo_scout.license_gate import LicenseStatus, classify_license
from ai_repo_scout.models import RankedRepo, RepoCandidate

CLUSTERS: tuple[str, ...] = (
    "ai_ml_fundamentals",
    "deep_learning_architectures",
    "reasoning_deep_thought",
    "llms_nlp",
    "computer_vision",
    "ai_agents_automation",
)

CLUSTER_LABELS: dict[str, str] = {
    "ai_ml_fundamentals": "AI & ML Fundamentals / General AI Research",
    "deep_learning_architectures": "Deep Learning Architectures",
    "reasoning_deep_thought": "Reasoning & Deep Thought Processes",
    "llms_nlp": "LLMs & NLP",
    "computer_vision": "Computer Vision",
    "ai_agents_automation": "AI Agents & Automation Frameworks",
}

HINT_WEIGHT = 0.5
# Specific technique clusters (reasoning, agents, vision) carry stronger evidence than generic
# LLM/deep-learning vocabulary, which frequently co-occurs with them.
SPECIFICITY_WEIGHT: dict[str, float] = {
    "reasoning_deep_thought": 2.0,
    "ai_agents_automation": 1.5,
    "computer_vision": 1.25,
}

WEIGHTS: dict[str, float] = {
    "stars": 25.0,
    "forks": 15.0,
    "commit_velocity": 20.0,
    "license_health": 15.0,
    "maintainer_activity": 15.0,
    "cluster_weight": 10.0,
}

# Keyword signals used to assign a candidate to a cluster. Order of CLUSTERS breaks ties.
CLUSTER_KEYWORDS: dict[str, tuple[str, ...]] = {
    "reasoning_deep_thought": (
        "reasoning",
        "chain-of-thought",
        "chain of thought",
        "tree-of-thought",
        "tree of thought",
        "self-reflection",
        "self-refine",
        "self-consistency",
        "test-time",
        "inference-time",
        "interpretability",
        "deep thought",
        "o1",
        "grpo",
        "rlvr",
        "verifier",
        "process reward",
    ),
    "ai_agents_automation": (
        "agent",
        "agents",
        "agentic",
        "multi-agent",
        "autogen",
        "crewai",
        "langgraph",
        "orchestration",
        "computer-use",
        "computer use",
        "gui agent",
        "browser automation",
        "browser-use",
        "playwright",
        "web navigation",
        "coding agent",
        "swe-agent",
        "automation",
        "workflow",
        "tool use",
        "tool-use",
        "mcp",
    ),
    "computer_vision": (
        "computer vision",
        "computer-vision",
        "vision",
        "image",
        "detection",
        "segmentation",
        "vit",
        "diffusion",
        "multimodal",
        "visual",
        "video",
        "ocr",
        "yolo",
        "opencv",
    ),
    "llms_nlp": (
        "llm",
        "llms",
        "large language model",
        "nlp",
        "language model",
        "transformer",
        "transformers",
        "text generation",
        "rag",
        "retrieval",
        "embedding",
        "tokenizer",
        "fine-tuning",
        "instruction",
        "chatbot",
    ),
    "deep_learning_architectures": (
        "deep learning",
        "deep-learning",
        "neural network",
        "neural-network",
        "pytorch",
        "tensorflow",
        "jax",
        "keras",
        "architecture",
        "cnn",
        "rnn",
        "attention",
        "framework",
        "autodiff",
        "gpu",
    ),
    "ai_ml_fundamentals": (
        "machine learning",
        "machine-learning",
        "ml",
        "scikit-learn",
        "sklearn",
        "fundamentals",
        "from scratch",
        "course",
        "tutorial",
        "research",
        "classical",
        "statistics",
        "reinforcement learning",
        "education",
    ),
}


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def days_since(value: str | None, now: datetime) -> float | None:
    parsed = _parse_time(value)
    if parsed is None:
        return None
    return max(0.0, (now - parsed).total_seconds() / 86400.0)


def _log_score(value: int, weight: float, ceiling: int) -> float:
    if value <= 0:
        return 0.0
    return min(weight, weight * math.log10(1 + value) / math.log10(1 + ceiling))


def stars_score(stars: int) -> float:
    return _log_score(stars, WEIGHTS["stars"], 200_000)


def forks_score(forks: int) -> float:
    return _log_score(forks, WEIGHTS["forks"], 50_000)


def commit_velocity_score(candidate: RepoCandidate, now: datetime) -> float:
    """Blend 30/90-day commit counts when known; otherwise fall back to push recency."""
    weight = WEIGHTS["commit_velocity"]
    c30, c90 = candidate.commits_30d, candidate.commits_90d
    if c30 is not None or c90 is not None:
        part30 = math.log10(1 + max(0, c30 or 0)) / math.log10(501)
        part90 = math.log10(1 + max(0, c90 or 0)) / math.log10(1501)
        return min(weight, weight * (0.6 * min(1.0, part30) + 0.4 * min(1.0, part90)))
    age = days_since(candidate.pushed_at, now)
    if age is None:
        return 0.0
    return weight * max(0.0, 1.0 - age / 365.0)


def license_health_score(spdx: str | None) -> float:
    status = classify_license(spdx)
    if status is LicenseStatus.PERMISSIVE_APPROVED:
        return WEIGHTS["license_health"]
    if status is LicenseStatus.COPYLEFT_REVIEW_REQUIRED:
        return 6.0
    return 3.0


def maintainer_activity_score(candidate: RepoCandidate, now: datetime) -> float:
    if candidate.archived:
        return 0.0
    age = days_since(candidate.last_commit_date or candidate.pushed_at, now)
    if age is None:
        return 0.0
    return WEIGHTS["maintainer_activity"] * max(0.0, 1.0 - age / 365.0)


def score_breakdown(candidate: RepoCandidate, now: datetime | None = None) -> dict[str, float]:
    moment = now or datetime.now(UTC)
    parts = {
        "stars": stars_score(candidate.stars),
        "forks": forks_score(candidate.forks),
        "commit_velocity": commit_velocity_score(candidate, moment),
        "license_health": license_health_score(candidate.license_spdx),
        "maintainer_activity": maintainer_activity_score(candidate, moment),
        "cluster_weight": WEIGHTS["cluster_weight"],
    }
    return {k: round(v, 2) for k, v in parts.items()}


def composite_score(candidate: RepoCandidate, now: datetime | None = None) -> float:
    return round(min(100.0, sum(score_breakdown(candidate, now).values())), 2)


def _signal_text(candidate: RepoCandidate) -> str:
    return (
        " ".join([candidate.full_name, candidate.description, " ".join(candidate.topics)])
        .lower()
        .replace("_", " ")
        .replace("-", " ")
    )


def _contains_keyword(text: str, keyword: str) -> bool:
    """Whole-token match so short keywords such as 'vit' or 'ml' do not match inside words."""
    normalized = keyword.lower().replace("_", " ").replace("-", " ")
    pattern = r"(?<![a-z0-9])" + re.escape(normalized) + r"(?:s|es)?(?![a-z0-9])"
    return re.search(pattern, text) is not None


def cluster_affinities(candidate: RepoCandidate) -> dict[str, float]:
    text = _signal_text(candidate)
    scores: dict[str, float] = {}
    for cluster in CLUSTERS:
        weight = SPECIFICITY_WEIGHT.get(cluster, 1.0)
        hits = weight * sum(1.0 for kw in CLUSTER_KEYWORDS[cluster] if _contains_keyword(text, kw))
        hint = HINT_WEIGHT * candidate.cluster_hints.count(cluster)
        scores[cluster] = hits + hint
    return scores


CLUSTER_PRIORITY: tuple[str, ...] = (
    "reasoning_deep_thought",
    "ai_agents_automation",
    "computer_vision",
    "llms_nlp",
    "deep_learning_architectures",
    "ai_ml_fundamentals",
)


def assign_cluster(candidate: RepoCandidate) -> str:
    """Pick the best-fitting cluster from keyword signals plus discovery hints.

    Hints (the query or curated list that surfaced the repo) add a small bonus, so explicit
    topic/description keywords decide; ties go to the more specific cluster.
    """
    scores = cluster_affinities(candidate)
    best = max(scores.values())
    if best <= 0:
        return "ai_ml_fundamentals"
    for cluster in CLUSTER_PRIORITY:
        if scores[cluster] == best:
            return cluster
    return "ai_ml_fundamentals"


def rank_candidates(
    candidates: Iterable[RepoCandidate],
    top_n: int = 20,
    now: datetime | None = None,
    balance: bool = True,
) -> list[RankedRepo]:
    """Score candidates and return a cluster-balanced top-N list ordered by composite score."""
    moment = now or datetime.now(UTC)
    seen: dict[str, RepoCandidate] = {}
    for cand in candidates:
        key = cand.full_name.lower()
        if key not in seen:
            seen[key] = cand
    scored: list[RankedRepo] = []
    for cand in seen.values():
        breakdown = score_breakdown(cand, moment)
        cluster = assign_cluster(cand)
        scored.append(
            RankedRepo(
                candidate=cand,
                cluster=cluster,
                category=CLUSTER_LABELS[cluster],
                score=round(min(100.0, sum(breakdown.values())), 2),
                breakdown=breakdown,
                license_status=classify_license(cand.license_spdx).value,
            )
        )
    scored.sort(key=lambda r: (-r.score, -r.candidate.stars, r.candidate.full_name.lower()))

    selected = balance_clusters(scored, top_n) if balance else scored[:top_n]
    selected.sort(key=lambda r: (-r.score, -r.candidate.stars, r.candidate.full_name.lower()))
    for index, item in enumerate(selected, start=1):
        item.rank = index
    return selected


def balance_clusters(scored: list[RankedRepo], top_n: int) -> list[RankedRepo]:
    """Give every cluster an equal quota, then fill any shortfall from the best remaining."""
    quota = top_n // len(CLUSTERS)
    buckets: dict[str, list[RankedRepo]] = {c: [] for c in CLUSTERS}
    for item in scored:
        buckets[item.cluster].append(item)
    selected: list[RankedRepo] = []
    chosen: set[int] = set()
    for cluster in CLUSTERS:
        for item in buckets[cluster][:quota]:
            selected.append(item)
            chosen.add(id(item))
    # Distribute remaining slots to the clusters with the fewest selections first,
    # taking each cluster's next-best candidate, so the six clusters stay balanced.
    while len(selected) < top_n:
        counts = {c: sum(1 for s in selected if s.cluster == c) for c in CLUSTERS}
        progressed = False
        for cluster in sorted(CLUSTERS, key=lambda c: counts[c]):
            nxt = next((i for i in buckets[cluster] if id(i) not in chosen), None)
            if nxt is not None:
                selected.append(nxt)
                chosen.add(id(nxt))
                progressed = True
                break
        if not progressed:
            break
    return selected[:top_n]


def cluster_counts(ranked: Iterable[RankedRepo]) -> dict[str, int]:
    counts = dict.fromkeys(CLUSTERS, 0)
    for item in ranked:
        counts[item.cluster] += 1
    return counts
