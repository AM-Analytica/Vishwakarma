# Vishwakarma

**Sankalp se srishti. Ideas to inception.**

Vishwakarma is an standalone AI agent orchestration harness built with Python and LangGraph. It orchestrates agents through a graph-based workflow, with a clean separation between the orchestration layer and the agents it coordinates.

## Milestone 1 — Brahma, Maya, Vishnu

Three components form the foundation:

| Component | Role | Description |
|-----------|------|-------------|
| **Brahma** | Orchestrator | The central LangGraph orchestrator. Executes a sequential workflow: Maya → Vishnu → Final State. |
| **Maya** | Design Agent | Mock agent or LLM-powered agent. Receives a requirement, returns an implementation plan. |
| **Vishnu** | Coding Agent | Mock agent for deterministic runs, or functional governed agent that turns Maya's plan into tested files. |

### Architecture

```
START → [Maya] → [conditional] → [Vishnu] → END
```

If Maya fails, the conditional edge routes directly to END, skipping Vishnu.

- **AgentBackend protocol** — minimal Python Protocol (`run(task, context) -> AgentResult`). Any object with this method satisfies the protocol. Mocks can be swapped for real agents without touching the graph.
- **AgentResult** — structured return (`success: bool, output: str, error: str | None`). Conveys success or failure from agents to the orchestrator.
- **Dependency injection** — Brahma receives `design_agent` and `coding_agent` at construction time. Node functions delegate to the injected agents.
- **Conditional routing** — If Maya fails, Vishnu is never invoked. If Vishnu fails, the workflow ends with a failed status.
- **In-memory state** — `WorkflowState(TypedDict)` with `requirement`, `plan`, `implementation`, `status`, `error`, `failed_agent` fields.
- **Error handling** — Agent exceptions and unsuccessful AgentResults are caught by node functions and recorded in state. Error messages are sanitized (no credentials).
- **Input validation** — Brahma validates agents at construction (TypeError) and requirements at invocation (ValueError). CLI returns exit code 1 on workflow failure.

### Installation

```bash
uv sync
```

### Usage

```bash
# Run a requirement through Brahma (mock Maya — default)
vishwakarma "Build a calculator"

# Use the LLM-powered Maya (requires OPENROUTER_API_KEY)
vishwakarma --maya llm "Build a calculator"

# Use functional Vishnu against an existing repository (real model is opt-in)
vishwakarma --vishnu functional --target-repo C:\path\to\repo "Build a calculator"

# Functional mode pauses for a human to approve generated artifacts before publication.
# Git delivery remains a governed control-plane operation; no protected-branch push or merge is performed.

# Persistent Veda project/session management
vishwakarma --veda-db .vishwakarma/veda.sqlite3 --veda-action project-create --target-repo C:\path\to\repo
vishwakarma --veda-db .vishwakarma/veda.sqlite3 --veda-action session-resume --session-id SESSION_ID

# Start the local Telegram long-polling adapter (token and allowlists stay in environment variables)
$env:VISHWAKARMA_TELEGRAM_TOKEN = "<local secret>"
$env:VISHWAKARMA_TELEGRAM_USER_IDS = "OWNER_TELEGRAM_ID"
$env:VISHWAKARMA_TELEGRAM_CHAT_IDS = "AUTHORIZED_CHAT_ID"
vishwakarma --telegram-action start --veda-db .vishwakarma/veda.sqlite3
vishwakarma --telegram-action stop --veda-db .vishwakarma/veda.sqlite3

Install the adapter dependency with `uv sync`. The MVP uses long polling only;
it does not expose a webhook or require inbound firewall access.

# Or as a module
uv run python -m vishwakarma "Build a calculator"
```

### Environment Variables (LLM Maya)

| Variable | Default | Description |
|----------|---------|-------------|
| `OPENROUTER_API_KEY` | (none) | API key for OpenRouter. Required for `--maya llm`. |
| `VISHWAKARMA_MODEL` | `z-ai/glm-5.2` | LLM model name |
| `VISHWAKARMA_BASE_URL` | `https://openrouter.ai/api/v1` | API endpoint URL |
| `VISHWAKARMA_TIMEOUT` | `60` | Request timeout in seconds |
| `VISHWAKARMA_MAX_TOKENS` | `4096` | Maximum output tokens |

### Testing

```bash
uv run pytest
```

## Project Structure

```
Vishwakarma/
├── pyproject.toml
├── README.md
├── .python-version
├── .gitleaks.toml           # Secret scanning config
├── src/
│   └── vishwakarma/
│       ├── __init__.py
│       ├── cli.py              # CLI entry point (--maya mock|llm)
│       ├── graph.py            # Brahma — the orchestrator
│       ├── state.py            # WorkflowState schema
│       ├── workspace.py        # WorktreeManager — Git worktree isolation
│       ├── prompts/
│       │   └── maya.md         # Maya system prompt
│       ├── agents/
│       │   ├── __init__.py
│       │   ├── base.py         # AgentBackend protocol + AgentResult
│       │   ├── maya.py         # Maya — mock design agent
│       │   ├── llm_maya.py     # Maya — LLM-powered design agent
│       │   └── vishnu.py      # Vishnu — mock coding agent
│       └── triveni/            # Central LLM gateway
│           ├── __init__.py
│           ├── interfaces.py   # LLMGateway protocol
│           ├── gateway.py      # EmbeddedTriveni — LiteLLM SDK
│           ├── profiles.py     # ProfileRegistry — YAML profiles
│           ├── credentials.py  # CredentialResolver — env vars
│           ├── usage.py        # UsageTracker — per-request tracking
│           ├── exceptions.py   # Typed exception hierarchy
│           └── default_profiles.yaml
├── config/triveni.yaml        # Project-level LLM profiles
├── infrastructure/triveni/    # Optional Docker deployment
├── tests/                     # 189 tests (188 pass, 1 skip)
├── .github/                   # CI workflow, PR template
├── conversations/             # Conversation logs
├── decisions/                 # Architecture Decision Records
└── docs/                      # Architecture docs, research
```

## Milestone 1.2 — Foundation Hardening

Built on top of Milestone 1:

- **AgentResult** dataclass — structured return replacing bare `str`. Carries `success`, `output`, `error`.
- **WorkflowState** expanded — added `status` ("running"/"completed"/"failed"), `error`, `failed_agent` fields.
- **Conditional routing** — if Maya fails, Vishnu is skipped. If Vishnu fails, workflow terminates with failed status.
- **Error handling** — node functions catch exceptions and unsuccessful AgentResults, recording errors in state without exposing credentials.
- **Input validation** — Brahma rejects invalid agents (TypeError) and invalid requirements (ValueError) at construction/invocation time.
- **CLI exit codes** — returns 1 on workflow failure, 0 on success.
- **Negative-path tests** — 33 tests covering happy path, agent failures, exceptions, input validation, and CLI exit codes.
- **Git repository** — initialized with .gitignore, Milestone 1 baseline committed separately.
- **Reproducibility** — narrowed requires-python to tested range, removed dead imports.

## Milestone 2 — LLM-Powered Maya

Replaced mock Maya with a real LLM-powered design agent while keeping Brahma and Vishnu unchanged.

- **LLMMayaAgent** — uses the OpenAI Python SDK pointed at OpenRouter (or any OpenAI-compatible endpoint). Makes exactly one API call per execution.
- **Mock MayaAgent retained** — deterministic tests use the mock. Default CLI mode is mock to prevent accidental API usage.
- **Environment-based configuration** — model, base URL, timeout, and max tokens via env vars with constructor override.
- **Credentials from env vars** — `OPENROUTER_API_KEY` only. Never in config files, logs, or error messages.
- **System prompt** — loaded from `prompts/maya.md`, packaged with the application.
- **CLI --maya mock|llm** — select Maya backend at runtime. Default: mock.
- **Token usage reporting** — `agent.last_usage` after each call. No cost tracking infrastructure.
- **Safe error handling** — all exceptions sanitized (type name only, no raw messages, no credentials).
- **Brahma exception sanitization** — existing raw exception formatting fixed; error messages no longer include `{e}`.
- **Integration tests** — require explicit opt-in (`VISHWAKARMA_INTEGRATION_TEST=1`), never run automatically.

## Out of Scope

- ModelBackend protocol (premature — OpenAI SDK already abstracts the model)
- Persistence (checkpointer, store)
- Timeout mechanism beyond SDK timeout
- Streaming
- Retry logic beyond SDK defaults
- Cost tracking infrastructure
- Additional agents beyond Maya and Vishnu
- Tool execution / conditional routing beyond Maya failure
- Configuration frameworks (constructor params + env vars suffice)

## Milestone 2.2 — Triveni: Central LLM Gateway

Triveni is the centralized LLM gateway for Vishwakarma. It runs as an independent local service via Docker Compose, providing provider connectivity, named LLM profiles, centralized credentials, and basic observability.

See [docs/architecture/triveni.md](docs/architecture/triveni.md) for full architecture documentation.

- **LiteLLM Proxy v1.108.17** (LTS, signed) deployed via Docker Compose
- **OpenRouter** configured as the initial provider
- **Three profiles:** architect (Maya), coding (Vishnu), economical (future)
- **Credentials:** centrally configured via `.env`, never in config.yaml or Git
- **Localhost only:** port bound to `127.0.0.1`, no external access
- **Authentication:** master key required for all API calls
- **Mock workflows:** unchanged — no Docker or Triveni required for mock agents

## Roadmap

| Milestone | Status | Description |
|-----------|--------|-------------|
| 1 | ✅ Complete | Brahma, Maya, Vishnu — baseline |
| 1.2 | ✅ Complete | Foundation hardening — error handling, validation, tests |
| 2 | ✅ Complete | LLM-Powered Maya — OpenAI SDK + OpenRouter |
| 2.1 | ✅ Complete | Live validation — end-to-end API call |
| 2.2 | ✅ Complete | Triveni — central LLM gateway foundation |
| 2.2.1 | ✅ Complete | Embedded Triveni — LLM gateway refactoring |
| 2.2.2 | ✅ Complete | GitHub integration and development governance |
| 2.3 | ✅ Complete | Maya migration to Triveni — gateway-routed inference |
| 3.0 | 🔬 Research | Vishnu architecture research |
| 3.1 | ✅ Complete | Workspace management and hardening |
| 3.2 | 🔬 Research | Revised Triveni external client research (provisionally accepted) |
| 4.0 | ✅ Complete | Dharma architecture and threat assessment |
| 4.1 | ✅ Complete | Dharma Core and foundational audit logging |
| 4.2 | ✅ Complete | Agent and tool authorization |
| 4.3 | 🔬 In Progress | Secure execution isolation architecture |
| — | Planned | Triveni HTTP interface implementation |
| — | Planned | Functional Vishnu implementation |
| — | Planned | Remaining Dharma capabilities and security hardening |
| — | Future | Persistent knowledge, mobile connectivity |
| Veda 1.0 | Proposed | Minimum viable persistent project context (planning only) |
| Verification 1.0 | Proposed | Independent implementation verification (planning only) |
| Benchmark 1.0 | Proposed | Agent effectiveness and operational benchmarking (planning only) |

**Status legend:** ✅ Complete (merged to main) · ⚠️ PR Open (functionally accepted, awaiting merge) · 🔬 Research (research only, not implementation) · Planned (not started)
