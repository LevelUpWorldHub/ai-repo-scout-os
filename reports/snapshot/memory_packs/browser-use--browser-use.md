# Memory Pack: browser-use/browser-use

- Pack ID: `mp-browser-use--browser-use-b86f035e38b9`
- Content SHA-256: `b86f035e38b96230c3d6146d7c823b178a4258da59aa86db80e79b1938e21e73`
- Generated at: 2026-12-20T22:55:16Z
- Source: https://github.com/browser-use/browser-use
- Stars: 123988 | Forks: 13921 | Last commit: 2026-12-16T19:51:23Z
- License: MIT (permissive_approved)
- Cluster: `ai_agents_automation` | Category: `ai_agents_automation`
- Rank: 6 | Composite score: 93.3

## Technique profile

- **reasoning_pattern:** observe-think-act browser loop: serialize DOM/screenshot state, plan, execute Playwright actions
- **modality:** text+vision
- **source_platform:** github
- **agent_paradigm:** browser-agent
- **tool_use_pattern:** hybrid

## Grok learning path

### Prerequisites

- Python fundamentals (functions, classes, virtual environments)
- Python functions and JSON/HTTP APIs
- Orientation in AI Agents & Automation Frameworks

### Core intuition

Stealth browser infrastructure for AI agents. 90.5% through bot walls on Stealth Bench V2, #1 of 7. Core technique: observe-think-act browser loop: serialize DOM/screenshot state, plan, execute Playwright actions.

### Architecture walkthrough

- Inspect: README and documentation
- Inspect: core library / model source
- Inspect: examples or notebooks
- Inspect: tests and CI workflows

### Build and wire guide

- Step 1 - Define the goal and tools: list the tools the browser-agent needs and give each a typed schema.
- Step 2 - Implement the loop: observe state, ask the model for the next step, execute it via hybrid, append the result.
- Step 3 - Add guardrails: step/time limits, allowlisted tools, dry-run mode and human approval for side effects.
- Step 4 - Wire memory and logging: persist the trajectory (inputs, tool calls, outputs) for replay and evaluation.
- Step 5 - Evaluate: run a fixed task suite, measure success rate, steps and cost, and iterate on prompts and tools.

### Grok tutor prompts

- Act as my tutor: explain the core idea of browser-use/browser-use from zero, using one concrete worked example.
- Walk me through the source of browser-use/browser-use and point to the files that implement: observe-think-act browser loop: serialize DOM/screenshot state, plan, execute Playwright actions.
- Quiz me with five questions on AI Agents & Automation Frameworks as implemented in browser-use/browser-use, then grade my answers.

### Common pitfalls

- Skipping the README/setup and misreading version-specific APIs
- Confusing benchmark numbers across different datasets or evaluation settings
- Treating generated explanations as evidence without checking the linked source

### Next steps

- Read the license and evidence links for browser-use/browser-use
- Compare with the other top-ranked repositories in the same cluster
- Build a small derivative experiment and document what changed

## Evidence

- https://github.com/browser-use/browser-use
- https://api.github.com/repos/browser-use/browser-use
- https://github.com/browser-use/browser-use/blob/HEAD/LICENSE
