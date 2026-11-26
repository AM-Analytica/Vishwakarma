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
START → [Maya] → [Hanuman] → END
```

- **AgentBackend protocol** — minimal Python Protocol (`run(task, context) -> str`). Any object with this method satisfies the protocol. Mocks can be swapped for real agents without touching the graph.
- **Dependency injection** — Brahma receives `design_agent` and `coding_agent` at construction time. Node functions delegate to the injected agents.
- **In-memory state** — `WorkflowState(TypedDict)` with `requirement`, `plan`, `implementation` fields.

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

## Out of Scope (Milestone 1)

- ModelBackend / real LLM integration
- Persistence (checkpointer, store)
- Conditional routing
- APIs / external integrations
- Real coding agents

These will be addressed in future milestones.