# Vishwakarma

**Sankalp se srishti. Ideas to inception.**

Vishwakarma is an standalone AI agent orchestration harness built with Python and LangGraph. It orchestrates agents through a graph-based workflow, with a clean separation between the orchestration layer and the agents it coordinates.

## Milestone 1 — Brahma, Maya, Hanuman

Three components form the foundation:

| Component | Role | Description |
|-----------|------|-------------|
| **Brahma** | Orchestrator | The central LangGraph orchestrator. Executes a sequential workflow: Maya → Hanuman → Final State. |
| **Maya** | Design Agent | Mock agent. Receives a requirement, returns a predefined implementation plan. |
| **Hanuman** | Coding Agent | Mock agent. Receives Maya's plan, returns a predefined implementation result. |

### Architecture

```
START → [Maya] → [conditional] → [Hanuman] → END
```

If Maya fails, the conditional edge routes directly to END, skipping Hanuman.

- **AgentBackend protocol** — minimal Python Protocol (`run(task, context) -> AgentResult`). Any object with this method satisfies the protocol. Mocks can be swapped for real agents without touching the graph.
- **AgentResult** — structured return (`success: bool, output: str, error: str | None`). Conveys success or failure from agents to the orchestrator.
- **Dependency injection** — Brahma receives `design_agent` and `coding_agent` at construction time. Node functions delegate to the injected agents.
- **Conditional routing** — If Maya fails, Hanuman is never invoked. If Hanuman fails, the workflow ends with a failed status.
- **In-memory state** — `WorkflowState(TypedDict)` with `requirement`, `plan`, `implementation`, `status`, `error`, `failed_agent` fields.
- **Error handling** — Agent exceptions and unsuccessful AgentResults are caught by node functions and recorded in state. Error messages are sanitized (no credentials).
- **Input validation** — Brahma validates agents at construction (TypeError) and requirements at invocation (ValueError). CLI returns exit code 1 on workflow failure.

### Installation

```bash
uv sync
```

### Usage

```bash
# Run a requirement through Brahma
vishwakarma "Build a calculator"

# Or as a module
uv run python -m vishwakarma "Build a calculator"
```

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
├── src/
│   └── vishwakarma/
│       ├── __init__.py
│       ├── cli.py              # CLI entry point
│       ├── graph.py            # Brahma — the orchestrator
│       ├── state.py             # WorkflowState schema
│       └── agents/
│           ├── __init__.py
│           ├── base.py          # AgentBackend protocol
│           ├── maya.py          # Maya — mock design agent
│           └── hanuman.py       # Hanuman — mock coding agent
├── tests/
│   ├── test_graph.py
│   ├── test_maya.py
│   └── test_hanuman.py
├── conversations/
├── decisions/
└── docs/
```

## Milestone 1.2 — Foundation Hardening

Built on top of Milestone 1:

- **AgentResult** dataclass — structured return replacing bare `str`. Carries `success`, `output`, `error`.
- **WorkflowState** expanded — added `status` ("running"/"completed"/"failed"), `error`, `failed_agent` fields.
- **Conditional routing** — if Maya fails, Hanuman is skipped. If Hanuman fails, workflow terminates with failed status.
- **Error handling** — node functions catch exceptions and unsuccessful AgentResults, recording errors in state without exposing credentials.
- **Input validation** — Brahma rejects invalid agents (TypeError) and invalid requirements (ValueError) at construction/invocation time.
- **CLI exit codes** — returns 1 on workflow failure, 0 on success.
- **Negative-path tests** — 33 tests covering happy path, agent failures, exceptions, input validation, and CLI exit codes.
- **Git repository** — initialized with .gitignore, Milestone 1 baseline committed separately.
- **Reproducibility** — narrowed requires-python to tested range, removed dead imports.

## Out of Scope

- ModelBackend / real LLM integration
- Persistence (checkpointer, store)
- Timeout mechanism
- APIs / external integrations
- Real coding agents

These will be addressed in future milestones.