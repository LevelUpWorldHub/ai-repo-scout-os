# AI Repo Scout OS

**The definitive curated source for learning AI innovation with Grok.**

AI Repo Scout OS discovers the most important open-source AI/ML projects across six equal-weight
clusters, ranks them with a transparent 0-100 score, and turns each one into an evidence-linked
**Grok-tutor memory pack** that takes a reader from zero to understanding (and building) the
technique with Grok as the tutor.

Maintained by Level Up World Ltd under [LevelUpWorldHub](https://github.com/LevelUpWorldHub).

## What it does

1. **Discovery engine** (`src/ai_repo_scout/discovery.py`) scans the live GitHub API for
   most-starred AI/ML repositories, recently active repositories, and curated awesome lists, for
   every cluster. It uses GH_TOKEN or GITHUB_TOKEN when present and falls back to
   unauthenticated requests if the token is rejected. Commit velocity (commits in the last 30 and
   90 days) and the latest commit date are pulled for the strongest candidates.
2. **Multi-platform cross-reference** (`src/ai_repo_scout/sources/multi_platform.py`) normalizes
   finds surfaced by Google, Bing, arXiv, Hugging Face, Gemini, ChatGPT, Perplexity, DeepSeek and
   other platforms back to their canonical GitHub repository while preserving `source_platform`.
3. **Six equal-weight clusters** (`src/ai_repo_scout/ranking.py`):

   | Cluster id | Cluster |
   | --- | --- |
   | `ai_ml_fundamentals` | AI & ML fundamentals / general AI research |
   | `deep_learning_architectures` | Deep learning architectures & frameworks |
   | `reasoning_deep_thought` | Reasoning & deep thought (CoT, ToT, self-reflection, agentic reasoning loops, test-time compute, trace interpretability) |
   | `llms_nlp` | LLMs & NLP |
   | `computer_vision` | Computer vision & visual/multimodal models |
   | `ai_agents_automation` | AI agents & automation frameworks (multi-agent orchestration, coding agents, computer-use/GUI agents, browser agents, build/CI-CD agents) |

4. **Memory-pack pipeline** (`src/ai_repo_scout/memory_packs.py`) writes JSON + Markdown packs,
   validates the schema, and deduplicates by SHA-256 content hash (`content_sha256`).
5. **License gate, hard seals, audit trail and lifecycle planner** govern any downstream work.

## Ranking score (0-100)

| Component | Weight | Method |
| --- | ---: | --- |
| Stars | 25 | `25 * log10(1+stars) / log10(200001)`, capped |
| Forks | 15 | `15 * log10(1+forks) / log10(50001)`, capped |
| Commit velocity | 20 | blend of 30-day (60%) and 90-day (40%) commit counts, log-scaled; push-recency fallback |
| License health | 15 | 15 permissive, 6 copyleft (review), 3 unknown/missing |
| Maintainer activity | 15 | `15 * max(0, 1 - days_since_last_commit/365)`, 0 if archived |
| Cluster weight | 10 | identical for all six clusters |

The top-20 is balanced: each cluster gets an equal quota (3), and the remaining slots go to the
clusters with the fewest selections first.

## Memory-pack schema

Every pack is validated against these mandatory fields:

`pack_id`, `content_sha256`, `generated_at`, `repo_full_name`, `source_url`, `stars`, `forks`, `last_commit_date`, `license_spdx`, `license_status`, `cluster`, `category`, `reasoning_pattern`, `modality`, `source_platform`, `agent_paradigm`, `tool_use_pattern`, `grok_learning_path`, `evidence_links`

- `license_status`: `permissive_approved | copyleft_review_required | unknown_blocked`
- `category`: `llm_architectures | deep_learning_frameworks | training_techniques | inference_optimizations | datasets | reasoning_systems | computer_vision | general_ai_research | ai_agents_automation`
- `agent_paradigm`: `multi-agent | single-agent-loop | computer-use | browser-agent | build-agent | none`
- `tool_use_pattern`: `function-calling | ReAct | code-as-action | vision-to-action | hybrid | none`
- `grok_learning_path`: `prerequisites`, `core_intuition`, `architecture_walkthrough`, `build_and_wire_guide`, `grok_tutor_prompts`, `common_pitfalls`, `next_steps`. For agent packs the build-and-wire guide teaches how to build and wire that agent type.

## License compliance gate

| License | Status | Derivative publishing |
| --- | --- | --- |
| MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, MPL-2.0, ISC | `permissive_approved` | allowed |
| GPL-*, AGPL-*, LGPL-* | `copyleft_review_required` | never auto-published; flagged for review |
| missing, NOASSERTION, other | `unknown_blocked` | blocked |

## Hard seals

Configured in `config/seals.json` (packaged copy in `src/ai_repo_scout/data/seals.json`) and enforced by `src/ai_repo_scout/seals.py`:

- `default_mode: inform_only`
- **Zero spend**: any spend above 0 USD raises `SealViolationError`.
- **No external posts**: the only pre-approved write is a GitHub publish under `LevelUpWorldHub`.
- **No upstream force-push**: force-push is refused on every remote, and pushes are refused to any remote not owned by `LevelUpWorldHub`.
- A seals file that weakens any seal is rejected at load time.

## 7-step autopilot lifecycle

`src/ai_repo_scout/lifecycle.py` plans, per repository: (1) clone and read, (2) static analysis and tests,
(3) fix bugs, (4) upgrade dependencies and modernize the build, (5) rebuild and verify,
(6) rename with a clear original name, (7) republish under `LevelUpWorldHub` with README, credits and
the memory pack. Dry-run is the default. It writes `plan.json`, `EVIDENCE.json`, `EVIDENCE.md` and
`DIFF_SUMMARY.md` locally and never publishes by itself. Copyleft or unknown licenses block the
write and publish steps. Every step is recorded in a JSONL audit log (`src/ai_repo_scout/audit.py`)
with path, inputs, outputs, pass/fail and timestamps.

## Install

Requires Python 3.11+. The package has **zero runtime dependencies** (standard library only).

```bash
python -m pip install -e ".[dev]"
```

## CLI

```bash
# Live six-cluster scan (dry-run / Inform-only), writes artifacts/top.json, top.md, memory_packs/
ai-repo-scout --audit-log artifacts/audit.jsonl scan --dry-run --output artifacts

# Reproducible offline scan from the committed metrics snapshot
ai-repo-scout scan --candidates data/candidates_snapshot.json --output artifacts

# Cross-reference multi-platform finds (JSON list) back to GitHub
ai-repo-scout scan --platform-finds finds.json --output artifacts

# Validate memory packs, or build them from a top.json report
ai-repo-scout packs --input artifacts/memory_packs/rasbt--reasoning-from-scratch.json
ai-repo-scout packs --input artifacts/top.json --output artifacts/memory_packs

# Plan the lifecycle for a target (dry-run by default)
ai-repo-scout lifecycle --target target.json --output artifacts/lifecycle

# License gate and seals
ai-repo-scout license MIT AGPL-3.0 none
ai-repo-scout seals --check-spend 1
ai-repo-scout seals --check-push https://github.com/tensorflow/tensorflow
```

Multi-platform finds file format:

```json
[
  {"title": "DeepSeek-R1", "platform": "DeepSeek", "url": "https://api-docs.deepseek.com/",
   "links": ["https://github.com/deepseek-ai/DeepSeek-R1"]}
]
```

## Automation

- `.github/workflows/ci.yml`: Python 3.11 and 3.12 matrix running `ruff check`, `ruff format --check`,
  `mypy src` (strict), `pytest -v` and a CLI smoke test.
- `.github/workflows/daily-scan.yml`: daily scan at 06:00 Pacific (cron `0 14 * * *` UTC, plus
  `workflow_dispatch`), running `ai-repo-scout scan --dry-run` and uploading artifacts. GitHub cron is
  fixed to UTC, so during daylight saving time (PDT) the run lands at 07:00 Pacific.

## Development

```bash
ruff check .
mypy src
pytest -v
```

## Data

`data/candidates_snapshot.json` holds live GitHub metrics captured on 2026-12-20 (about 14:19 PT) for
reproducible offline scans and tests. The `reports/` directory holds the latest scan output.

## License

MIT. See [LICENSE](LICENSE). Rediscovered upstream projects keep their own licenses; see each
memory pack's `license_status`.
