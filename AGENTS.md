# AGENTS.md — Vishwakarma

> **Sankalp se srishti. Ideas to inception.**

This file establishes project-wide instructions for Hermes and any future AI coding agents working on Vishwakarma. **Read this file before starting any Vishwakarma task.**

## Project Overview

Vishwakarma is a standalone AI agent orchestration harness built with Python and LangGraph. It orchestrates agents through a graph-based workflow with a clean separation between orchestration (Brahma), agents (Maya, Hanuman), and LLM infrastructure (Triveni).

## Current Architecture

```
Vishwakarma Python Runtime
├── Brahma (LangGraph orchestrator — sequential workflow)
├── Agents (AgentBackend Protocol — Maya, Hanuman, future)
└── Triveni (embedded LLM gateway — LiteLLM SDK)
    ├── ProfileRegistry (YAML-based)
    ├── CredentialResolver (env vars, lazy)
    ├── UsageTracker (per-request)
    └── LiteLLM SDK → OpenRouter / OpenAI / Anthropic / ...
```

- **Brahma** orchestrates workflow: Maya → [conditional] → Hanuman → END
- **Maya** is the design agent (mock or LLM-powered via OpenRouter)
- **Hanuman** is the coding agent (currently mock)
- **Triveni** is the embedded LLM gateway (not an agent, not autonomous)

## Component Responsibilities

| Component | Role | What It Knows About |
|-----------|------|---------------------|
| Brahma | Workflow orchestration | Agent execution lifecycle, state, routing |
| Maya | Design agent | Requirements → implementation plans |
| Hanuman | Coding agent | Plans → implementation results |
| Triveni | LLM gateway | Provider connectivity, profiles, credentials |
| AgentBackend | Protocol interface | `run(task, context) → AgentResult` |
| LLMGateway | Protocol interface | `complete(profile, messages) → LLMResponse` |

## Repository Structure

```
Vishwakarma/
├── src/vishwakarma/
│   ├── agents/          # Maya, Hanuman, LLMMayaAgent, AgentBackend
│   ├── triveni/         # Embedded LLM gateway (profiles, credentials, gateway)
│   ├── prompts/         # System prompts (maya.md)
│   ├── graph.py         # Brahma — orchestrator
│   ├── state.py         # WorkflowState
│   └── cli.py           # CLI (--maya mock|llm)
├── config/triveni.yaml  # Project-level LLM profiles
├── infrastructure/triveni/  # Optional standalone Docker deployment
├── tests/               # pytest (149 tests)
├── docs/architecture/   # Architecture docs + diagram
├── conversations/       # Conversation logs
├── decisions/           # Architecture decision records (ADRs)
└── .github/             # CI workflows, PR templates
```

## Development Commands

```bash
# Install dependencies
uv sync

# Run tests (no Docker, no API keys needed)
uv run pytest

# Run CLI (mock mode — default)
uv run vishwakarma "Build a calculator"

# Run CLI (LLM mode — requires OPENROUTER_API_KEY)
uv run vishwakarma --maya llm "Build a calculator"
```

## Dependency Management

- **uv** is the package manager — use `uv add` / `uv sync`, not pip
- All dependencies are pinned in `pyproject.toml` and locked in `uv.lock`
- Python 3.12 (`.python-version`)
- Dev dependencies (pytest, pyyaml) are in the `dev` group

## Testing Requirements

- **All tests must pass before any commit.** Run `uv run pytest` before committing.
- **No paid LLM API calls in tests.** Mock all external calls.
- **Integration tests require explicit opt-in:** `VISHWAKARMA_INTEGRATION_TEST=1`
- Tests live in `tests/` and follow `test_*.py` naming convention
- Every new component must have corresponding tests

## Git Branching Strategy

- **`main`** = reviewed and accepted project baselines. Never commit directly to main.
- **Milestone branches:** `milestone/2.3-maya-triveni`, `milestone/3-hanuman-llm`
- **Fix branches:** `fix/triveni-config-validation`
- **Docs branches:** `docs/architecture-update`

### Workflow per milestone:
1. Verify working tree is clean
2. `git fetch origin && git checkout main && git pull --ff-only`
3. `git checkout -b milestone/X.Y-description`
4. Implement, test, commit incrementally
5. `git push -u origin milestone/X.Y-description`
6. Run full regression suite
7. Create PR (or prepare PR summary for owner)

**Do not merge milestone branches into main without explicit owner approval.**

## Commit Policy

- Use conventional commit prefixes: `feat:`, `fix:`, `test:`, `docs:`, `chore:`
- Commit messages: short imperative summary + blank line + detailed body
- Example: `feat(triveni): add profile configuration validation`
- **Inspect `git diff` and staged files before every commit.**
- **Run `uv run pytest` before every commit.**
- **Do not blindly `git add -A`.** Stage only relevant files.
- **Do not create empty commits.**
- **If tests fail, do not commit. Report the failure.**

## Secret Management

- **No credentials in source code, config files, logs, or documentation.**
- Credentials are read exclusively from environment variables.
- `.env` files are gitignored and never committed.
- `.env.example` files contain only placeholder values (REPLACE-WITH-YOUR-...).
- **Never print or log API key values.**
- **Never paste credentials into conversations.**
- If a secret is discovered in Git history, stop and report — do not push.

## Pull Request Workflow

1. Create PR from milestone branch to `main`
2. Use the PR template (`.github/pull_request_template.md`)
3. Hermes must **not** approve or merge its own PRs
4. Owner reviews and approves
5. Owner merges (or provides merge approval)
6. Tag the merged baseline: `git tag -a milestone-X.Y.Z <commit>`

## Architecture Decision Records

- Record every significant architectural decision in `decisions/`
- Format: `YYYY-MM-DD-NN-description.md`
- Include: decision, rationale, implications, status
- Do not rewrite historical decisions to conceal original choices

## Milestone Acceptance

- All acceptance criteria from the milestone specification must be met
- All regression tests must pass
- No secrets exposed
- Documentation updated
- Architecture diagram updated if architecture changed
- Owner approval required before marking complete

## Restrictions

- **No destructive Git operations** without explicit approval: force push, history rewrite, branch deletion, tag deletion
- **No paid LLM inference** without explicit owner approval
- **No new agents, abstractions, or features** beyond the milestone scope
- **No application architecture changes** in governance/documentation milestones
- **Do not begin subsequent milestones** without explicit owner approval

## Playbook Reference

This project follows the AI Engineering Playbook:

- **Version:** v1.0.0
- **Repository:** AM-Analytica/ai-engineering-playbook
- **Commit:** `5cec6f1`
- **Registry:** `registry.yaml` in the playbook repository

The playbook is the authoritative source of organization-wide engineering governance. Before any implementation task:

1. Read `registry.yaml` for applicable policies.
2. Follow the policy hierarchy: universal → profile → project → task.
3. Report the playbook version in all implementation reports.
4. If instructions conflict with mandatory policies, stop and report.
5. If mandatory policies cannot be loaded, stop and report.

The playbook does not modify Vishwakarma's code, architecture, or configuration — it is a governance reference only. Do not duplicate playbook policies in this file; reference them instead.

### Playbook-Related Existing Rules

The following existing Vishwakarma rules correspond to playbook policies. No conflicts have been identified — existing rules are consistent with or stricter than playbook requirements:

| Vishwakarma rule | Playbook policy | Notes |
|------------------|----------------|-------|
| Never commit directly to `main` | POL-GIT-001 | Consistent |
| Conventional commit prefixes | POL-GIT-002 | Consistent |
| Run `uv run pytest` before every commit | STD-TST-001 | Consistent |
| No credentials in source code | POL-SEC-001 | Consistent |
| Hermes must not approve or merge its own PRs | POL-DEV-006 | Consistent |
| No paid LLM inference without owner approval | POL-DEV-002 | Consistent |
| No destructive Git operations | POL-GIT-007 | Consistent |

## Documentation Conventions

- Conversation logs in `conversations/YYYY-MM-DD_N.md`
- Decision records in `decisions/YYYY-MM-DD-NN-description.md`
- Architecture docs in `docs/architecture/`
- Architecture diagram: `docs/architecture/vishwakarma-architecture.html`
- Update README.md roadmap table after each milestone
- ADRs should reference the playbook version they were decided against

## Progressive Context Loading

At the beginning of each session, load context in this order:

1. **Read `AGENTS.md`** (this file) — permanent engineering instructions.
2. **Read `docs/PROJECT-STATE.md`** — current milestone, active PR, blockers, next authorized action. Under 150 lines.
3. **Verify actual Git state** — `git fetch origin`, `git log --oneline -5`, `git branch`, `git tag -l 'milestone-*'`.
4. **Load task-relevant files only** — the specific roadmap section, ADRs, policies, and source files relevant to the current task.

Do not load the entire `docs/` directory or historical milestone reports unless the current task requires them.

Never omit mandatory security or governance context (secret management, approval gates, sandbox controls) to reduce token consumption.

### Authoritative Context Files

| File | Responsibility |
|------|---------------|
| `AGENTS.md` | Permanent engineering instructions and context-loading protocol |
| `docs/PROJECT-STATE.md` | Current milestone, release status, active PR, blockers, next authorized action |
| `docs/ROADMAP.md` | Milestone sequence, dependencies, acceptance criteria |
| `docs/DECISIONS.md` | Index of approved architectural decisions and ADRs |

## Compact Communication Protocol

Routine completion reports should remain under 300 words and follow this format:

```
- Milestone:
- Status:
- PR:
- Exact commit SHA:
- CI:
- Test results:
- Changes:
- Exceptions:
- Blockers:
- Decisions required:
- Evidence references:
- Next authorized action:
```

Persist detailed implementation reports, test evidence, and security findings in the repository (e.g., `docs/`). Do not repeat previously approved architecture, policies, roadmap, or acceptance criteria unless they have changed.

Material security findings and blockers must never be omitted for brevity.

## Session Checkpoint Protocol

Before context compaction, session termination, or milestone handover:

1. Update `docs/PROJECT-STATE.md` with current state.
2. Record completed and pending work.
3. Record unresolved decisions and blockers.
4. Record branch, commit, and PR identities.
5. Reference supporting evidence (doc paths, commit SHAs).
6. Record the next explicitly authorized action.

A fresh session must be able to resume work using repository context without the complete previous conversation.

Checkpoint content documents state — it does not authorize new work or override existing approval gates.
