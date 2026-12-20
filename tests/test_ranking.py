from __future__ import annotations

from datetime import UTC, datetime

from ai_repo_scout.models import RepoCandidate
from ai_repo_scout.ranking import (
    CLUSTERS,
    WEIGHTS,
    assign_cluster,
    balance_clusters,
    cluster_counts,
    composite_score,
    forks_score,
    license_health_score,
    rank_candidates,
    score_breakdown,
    stars_score,
)
from conftest import make_candidate

NOW = datetime(2026, 12, 20, tzinfo=UTC)


def test_six_equal_weight_clusters() -> None:
    assert len(CLUSTERS) == 6
    assert set(CLUSTERS) == {
        "ai_ml_fundamentals",
        "deep_learning_architectures",
        "reasoning_deep_thought",
        "llms_nlp",
        "computer_vision",
        "ai_agents_automation",
    }
    assert sum(WEIGHTS.values()) == 100.0


def test_log_scaling_is_monotonic_and_capped() -> None:
    assert stars_score(0) == 0
    assert stars_score(100) < stars_score(10_000) < stars_score(150_000)
    assert stars_score(10_000_000) == WEIGHTS["stars"]
    assert forks_score(10_000_000) == WEIGHTS["forks"]


def test_license_health_ordering() -> None:
    assert license_health_score("MIT") > license_health_score("GPL-3.0") > license_health_score(None)


def test_breakdown_sums_to_composite_and_within_bounds() -> None:
    cand = make_candidate("a/b", stars=50_000, forks=5_000, commits_30d=100, commits_90d=300)
    breakdown = score_breakdown(cand, NOW)
    assert set(breakdown) == set(WEIGHTS)
    assert breakdown["cluster_weight"] == 10.0
    assert composite_score(cand, NOW) == round(sum(breakdown.values()), 2)
    assert 0 <= composite_score(cand, NOW) <= 100


def test_archived_repo_has_zero_maintainer_activity() -> None:
    cand = make_candidate("a/b", archived=True)
    assert score_breakdown(cand, NOW)["maintainer_activity"] == 0


def test_stale_repo_scores_lower_than_active() -> None:
    active = make_candidate("a/active", commits_30d=200, commits_90d=600)
    stale = make_candidate(
        "a/stale",
        commits_30d=0,
        commits_90d=0,
        pushed_at="2023-01-01T00:00:00Z",
        last_commit_date="2023-01-01T00:00:00Z",
    )
    assert composite_score(active, NOW) > composite_score(stale, NOW)


def test_cluster_assignment_by_keywords() -> None:
    assert assign_cluster(make_candidate("x/tree-of-thought-llm", description="Tree of Thoughts")) == (
        "reasoning_deep_thought"
    )
    assert assign_cluster(make_candidate("x/browser-agent", topics=["browser-automation", "agents"])) == (
        "ai_agents_automation"
    )
    assert assign_cluster(make_candidate("x/vit", description="Vision transformer for image classification")) == (
        "computer_vision"
    )
    assert assign_cluster(make_candidate("x/unknown-thing")) == "ai_ml_fundamentals"


def test_short_keywords_do_not_match_inside_words() -> None:
    # "vit" must not match "vitamin"; no signals -> default cluster.
    assert assign_cluster(make_candidate("x/vitamin-tracker")) == "ai_ml_fundamentals"


def _balanced_pool() -> list[RepoCandidate]:
    descriptions = {
        "ai_ml_fundamentals": "machine learning fundamentals course",
        "deep_learning_architectures": "deep learning neural network framework",
        "reasoning_deep_thought": "chain-of-thought reasoning",
        "llms_nlp": "large language model llm nlp",
        "computer_vision": "computer vision image segmentation",
        "ai_agents_automation": "multi-agent automation framework",
    }
    pool: list[RepoCandidate] = []
    for cluster, desc in descriptions.items():
        for i in range(6):
            pool.append(make_candidate(f"{cluster}/repo{i}", description=desc, stars=1000 * (i + 1)))
    return pool


def test_top20_is_balanced_across_clusters() -> None:
    ranked = rank_candidates(_balanced_pool(), top_n=20, now=NOW)
    counts = cluster_counts(ranked)
    assert len(ranked) == 20
    assert all(3 <= n <= 4 for n in counts.values()), counts
    assert [r.rank for r in ranked] == list(range(1, 21))
    scores = [r.score for r in ranked]
    assert scores == sorted(scores, reverse=True)


def test_balance_fills_shortfall_from_other_clusters() -> None:
    pool = [c for c in _balanced_pool() if not c.full_name.startswith("computer_vision")]
    ranked = rank_candidates(pool, top_n=20, now=NOW)
    assert len(ranked) == 20
    assert cluster_counts(ranked)["computer_vision"] == 0


def test_duplicate_candidates_deduplicated() -> None:
    cand = make_candidate("Dup/Repo", description="llm")
    ranked = rank_candidates([cand, make_candidate("dup/repo", description="llm")], top_n=20, now=NOW)
    assert len(ranked) == 1


def test_snapshot_ranking_balanced(snapshot_candidates: list[RepoCandidate]) -> None:
    ranked = rank_candidates(snapshot_candidates, top_n=20)
    assert len(ranked) == 20
    counts = cluster_counts(ranked)
    assert min(counts.values()) >= 2, counts
    assert balance_clusters([], 20) == []
