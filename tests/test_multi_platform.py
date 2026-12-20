from __future__ import annotations

import pytest

from ai_repo_scout.sources.multi_platform import (
    canonical_github_repo,
    merge_platforms,
    normalize_find,
    normalize_finds,
    normalize_platform,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("https://github.com/rasbt/reasoning-from-scratch", "rasbt/reasoning-from-scratch"),
        ("http://www.github.com/lucidrains/vit-pytorch/", "lucidrains/vit-pytorch"),
        ("https://github.com/huggingface/smolagents.git", "huggingface/smolagents"),
        ("https://github.com/browser-use/browser-use/tree/main/browser_use", "browser-use/browser-use"),
        ("gh:princeton-nlp/tree-of-thought-llm", "princeton-nlp/tree-of-thought-llm"),
        ("See code at github.com/deepseek-ai/DeepSeek-R1.", "deepseek-ai/DeepSeek-R1"),
        ("https://github.com/topics/llm", None),
        ("https://arxiv.org/abs/2305.10601", None),
    ],
)
def test_canonical_github_repo(text: str, expected: str | None) -> None:
    assert canonical_github_repo(text) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Google Search", "google"),
        ("Bing", "bing"),
        ("Hugging Face", "huggingface"),
        ("ChatGPT", "chatgpt"),
        ("Perplexity", "perplexity"),
        ("DeepSeek", "deepseek"),
        ("Gemini", "gemini"),
        ("arXiv", "arxiv"),
        (None, "web"),
    ],
)
def test_normalize_platform(name: str | None, expected: str) -> None:
    assert normalize_platform(name) == expected


def test_find_cross_referenced_from_links_preserves_platform() -> None:
    find = normalize_find(
        {
            "title": "DeepSeek-R1 paper",
            "platform": "DeepSeek",
            "url": "https://api-docs.deepseek.com/",
            "links": ["https://arxiv.org/abs/2501.12948", "https://github.com/deepseek-ai/DeepSeek-R1"],
        }
    )
    assert find.source_platform == "deepseek"
    assert find.github_full_name == "deepseek-ai/DeepSeek-R1"
    assert find.github_url == "https://github.com/deepseek-ai/DeepSeek-R1"
    assert find.cross_referenced


def test_find_from_arxiv_url_infers_platform() -> None:
    find = normalize_find(
        {
            "title": "ToT",
            "url": "https://arxiv.org/abs/2305.10601",
            "text": "Code: github.com/princeton-nlp/tree-of-thought-llm",
        }
    )
    assert find.source_platform == "arxiv"
    assert find.github_full_name == "princeton-nlp/tree-of-thought-llm"


def test_uncross_referenced_find() -> None:
    find = normalize_find({"title": "Closed model", "platform": "Gemini", "url": "https://gemini.google.com"})
    assert not find.cross_referenced
    assert find.to_dict()["github_url"] is None


def test_bare_owner_repo_and_merge() -> None:
    finds = normalize_finds(
        [
            {"platform": "google", "github_repo": "huggingface/smolagents"},
            {"platform": "perplexity", "url": "https://github.com/huggingface/smolagents"},
            {"platform": "chatgpt", "url": "https://example.com/no-repo"},
        ]
    )
    assert finds[0].github_full_name == "huggingface/smolagents"
    merged = merge_platforms(finds)
    assert merged == {"huggingface/smolagents": ["google", "perplexity"]}
