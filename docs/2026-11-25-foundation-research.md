# Foundation Research & Proposed Design

**Date:** 2026-11-25
**Phase:** Foundation (no implementation)
**Status:** Awaiting approval

---

## 1. Environment Inspection

| Component | Version / Status |
|-----------|----------------|
| Python | 3.14.7 |
| pip | 26.2.1 (targets python 3.11 in Hermes venv) |
| uv | 0.12.18 |
| pydantic | 2.13.4 |
| pydantic-settings | 2.14.2 |
| fastapi | 0.133.1 |
| uvicorn | 0.41.0 |
| openai | 2.24.0 |
| langgraph | **NOT installed** |
| langchain | **NOT installed** |

**Recommendation:** Create a dedicated virtual environment for the Vishwakarma project using `uv` (fast, lockfile-based). Install `langgraph` and `langchain-core` as core dependencies. Do NOT install full `langchain` unless we need its integrations — LangGraph works standalone.

---

## 2. LangGraph Research: Execution, State, and Persistence

### 2.1 What LangGraph Is

LangGraph is a **low-level orchestration framework and runtime** for long-running, stateful agents. You define workflows as **graphs** composed of:

- **State** — a shared schema (TypedDict, Pydantic model, or dataclass) that all nodes read and write
- **Nodes** — Python functions that receive state, do work, and return state updates
- **Edges** — connections between nodes (deterministic or conditional)

Key principle: **LangGraph does not prescribe prompts or agent architecture.** It provides the orchestration layer — you bring the agent logic.

### 2.2 Execution Model

- A graph is built with `StateGraph(State)`, populated with `add_node()` and `add_edge()`, then compiled with `.compile()`.
- Execution proceeds in **super-steps**: one "tick" where all nodes scheduled for that step execute (potentially in parallel).
- Nodes are plain Python functions: `def node(state: State) -> dict`. They return **updates** (not the full state), and reducers merge those updates.
- Conditional edges allow routing based on state — this is how agent loops work (e.g., "if the agent wants to call a tool, route to tool node; otherwise route to END").

### 2.3 State Management

- State is defined as a `TypedDict` (preferred), Pydantic model, or dataclass.
- Each field can have a **reducer** — a function that controls how updates merge:
  - No reducer → updates **replace** the value
  - `Annotated[list, add]` → updates are **appended**
  - `add_messages` → smart message handling (append by default, update by ID, accepts shorthand formats)
- `Overwrite` wrapper can bypass a reducer to reset a field directly
- `MessagesState` is a prebuilt state with a `messages` field using `add_messages`

### 2.4 Persistence

Two complementary systems:

**Checkpointers** (short-term, per-thread):
- Save a complete snapshot of graph state at each super-step boundary
- Enable: conversation continuity, human-in-the-loop (pause/resume), time-travel (fork from any point), fault tolerance (resume after crash)
- Backends: `InMemorySaver` (dev, lost on restart), `SqliteSaver` (local file), `PostgresSaver` (production)
- Thread identified by `thread_id` in config; `graph.get_state(config)` retrieves latest snapshot
- A checkpointer stores two tables: checkpoints (one row per superstep, serialized state) and writes (one row per node output within a superstep)

**Stores** (long-term, cross-thread):
- Key-value data outside graph state
- Use for: user preferences, facts, shared knowledge across conversations
- `InMemoryStore` for dev; backed by databases in production

**Usage pattern:**
```python
graph = builder.compile(checkpointer=checkpointer, store=store)
result = graph.invoke(input, config={"configurable": {"thread_id": "thread-1"}})
```

---

## 3. Proposed Minimal Project Structure

```
Vishwakarma/
├── pyproject.toml          # uv-managed project, dependencies, metadata
├── README.md
├── .python-version        # pin Python version
│
├── src/
│   └── vishwakarma/
│       ├── __init__.py
│       ├── graph.py            # StateGraph definition, node wiring, compile
│       ├── state.py            # State schema (TypedDict) + reducers
│       ├── nodes.py            # Node functions (orchestration logic only)
│       ├── edges.py            # Conditional edge routing functions
│       │
│       ├── models/             # Model interface + implementations
│       │   ├── __init__.py
│       │   └── base.py         # Protocol/ABC for model backends
│       │
│       ├── agents/             # Agent interface + implementations
│       │   ├── __init__.py
│       │   └── base.py         # Protocol/ABC for agent backends
│       │
│       └── persistence/
│           ├── __init__.py
│           └── checkpointer.py # Checkpointer setup (dev: in-memory, prod: sqlite)
│
├── tests/
│   └── test_graph.py           # Smoke test: graph compiles and runs a mock node
│
├── conversations/             # (existing — conversation logs)
├── decisions/                 # (existing — design decisions)
└── docs/                      # (existing — this file)
```

**Design principles applied:**
- `src/` layout — standard Python packaging, prevents accidental imports
- One responsibility per file — easy to reason about, easy to grow
- `models/` and `agents/` as separate packages with only a `base.py` protocol each — no premature implementations, but the seams are visible from day one
- `persistence/` isolated so swapping checkpointer backends is a config change, not a code change
- No `config.py` or `main.py` yet — we don't know enough about runtime needs to add them

---

## 4. Model & Agent Independence: How It Works

The core question: how do we keep LangGraph orchestration decoupled from specific LLM providers (OpenAI, Anthropic, local models) and specific coding agent implementations (Claude Code, Codex, custom agents)?

### 4.1 The Key Insight

**LangGraph nodes are plain Python functions.** The graph definition only knows about:
- State schema (typed dict)
- Node function signatures (state in, state updates out)
- Edge routing (based on state values)

The graph never imports a model, never calls an API, never knows what an "agent" is. All of that lives **inside node functions**. This is the natural seam.

### 4.2 Proposed Approach: Protocol Interfaces

Define minimal Python protocols (structural subtyping, no inheritance required):

**Model backend** — any callable that takes messages and returns a response:
```python
# models/base.py (conceptual — not implementing yet)
class ModelBackend(Protocol):
    def invoke(self, messages: list, **kwargs) -> ModelResponse: ...
```

**Agent backend** — any callable that takes a task description and returns a result:
```python
# agents/base.py (conceptual — not implementing yet)
class AgentBackend(Protocol):
    def run(self, task: str, context: dict) -> AgentResult: ...
```

Node functions receive these via **dependency injection** (passed into the graph at construction time, not imported at module level):

```python
# Conceptual — how a node would use an injected model
def reason_node(state: State, model: ModelBackend) -> dict:
    response = model.invoke(state["messages"])
    return {"messages": [response.message]}
```

### 4.3 Why This Works

- **Swap providers without touching the graph.** OpenAI today, Anthropic tomorrow, local Ollama next week — each is a different `ModelBackend` implementation. The graph, state, and edges don't change.
- **Swap coding agents without touching orchestration.** Claude Code, Codex, a custom agent — each is an `AgentBackend`. The graph routes to "the agent node"; the agent node delegates to whatever backend was injected.
- **Test without real models.** Inject a mock `ModelBackend` that returns canned responses. The entire graph can be tested deterministically.
- **No framework lock-in.** Protocols are structural (duck typing). Implementations don't need to import our code or inherit our classes. Any object with the right method signature works.

### 4.4 What We Explicitly Avoid (No Premature Abstractions)

- **No** model registry or factory pattern yet — just inject the instance
- **No** agent configuration DSL or YAML — just Python objects
- **No** plugin system or dynamic loading — just imports
- **No** abstract base classes with deep inheritance hierarchies — just protocols
- **No** middleware/hooks system — add it when we have a concrete need
- **No** config management framework — start with environment variables / simple settings

---

## 5. Dependency Plan (for when we implement)

| Package | Purpose | Required? |
|---------|---------|-----------|
| `langgraph` | Core orchestration runtime | Yes |
| `langchain-core` | Message types, basic integrations | Likely (for message types) |
| `langgraph-checkpoint-sqlite` | SQLite checkpointer for dev persistence | Yes (dev) |
| `pydantic` | Already installed; use for settings/config | Yes |
| `openai` | Already installed; first model backend | Optional (first impl) |

---

## 6. Open Questions for User

1. **First model backend**: Start with OpenAI (already installed) or do you want a local model option too?
2. **First agent backend**: What should the first coding agent be? (Claude Code CLI, Codex CLI, a custom LLM-based agent, or just a mock for now?)
3. **Runtime**: Should the harness run as a CLI tool, a library, or a server (FastAPI is already available)?
4. **Scope of "agent orchestration"**: Are we orchestrating multiple agents on a single task (multi-agent graph), or routing a single agent through a workflow (plan → code → review → test)?
