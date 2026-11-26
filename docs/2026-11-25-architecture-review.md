# Architecture Review — Vishwakarma Milestone 1

**Date:** 2026-11-25
**Reviewer:** Hermes Agent
**Status:** Presented for approval — no code modified

---

## 1. Separation of Responsibilities: Brahma, Maya, Hanuman

### Current State
- **Brahma** (`graph.py`): Owns the LangGraph workflow — builds the graph, defines node functions, wires edges, exposes `run()`. Node functions map state fields to agent calls. This is the right home for orchestration logic.
- **Maya** (`maya.py`): Receives a requirement string, returns a plan string. Pure transformation, no awareness of the graph or state. Clean.
- **Hanuman** (`hanuman.py`): Receives a plan string, returns an implementation string. Same pattern. Clean.

### Finding: Clean, with one cosmetic flaw

**Flaw 1 — Dead import of `AgentBackend` in Maya and Hanuman.**
`maya.py` and `hanuman.py` both import `AgentBackend` from `.base`, but neither class references it — they don't inherit from it and don't use it as a type annotation. The protocol is satisfied *structurally* (duck typing), not by inheritance. The import is dead code that misleads readers into thinking there's a code-level dependency.

```python
# maya.py — this import is unused
from .base import AgentBackend

class MayaAgent:  # does NOT inherit AgentBackend
    ...
```

**Severity:** Low (cosmetic, but misleading).

---

## 2. AgentBackend and Real Coding Agents (Failures, Timeouts)

### Current Protocol
```python
@runtime_checkable
class AgentBackend(Protocol):
    def run(self, task: str, context: dict) -> str: ...
```

### Flaw 2 — Return type cannot convey failure
`run() -> str` has no way to signal that the agent failed. A real coding agent can:
- Raise an exception (network error, bad exit code, command not found)
- Time out (long-running subprocess)
- Return a partial or empty result

Currently, if `run()` raises, the exception propagates uncaught through the LangGraph node, crashes the graph, and the caller gets a raw exception — no state is recorded about what happened or where.

### Flaw 3 — No error handling in Brahma's node functions
`_maya_node` and `_hanuman_node` call `self.design_agent.run(...)` and `self.coding_agent.run(...)` with no try/except:

```python
def _maya_node(self, state: WorkflowState) -> dict:
    plan = self.design_agent.run(state["requirement"], dict(state))
    return {"plan": plan}
```

If the agent raises, the exception escapes the node. LangGraph will propagate it, but there's no mechanism to capture the failure in state, log it, or allow the workflow to continue/branch. For a mock-only milestone this is tolerable, but it's a concrete gap: the moment we add a real agent, failures become unhandled.

### Flaw 4 — No timeout mechanism
There is no way to enforce a timeout on agent execution. A real coding agent (subprocess-based, API-based) can hang indefinitely. The protocol and the node functions have no timeout parameter.

### Flaw 5 — `context: dict` is unstructured
The context parameter is `dict` with no contract about what keys exist. Brahma passes `dict(state)` — the entire state. Agents that want to read specific fields must know the state shape by convention, not by contract. This works for two mock agents but will break when real agents need to know what context to expect.

**Severity of 2-5:** Medium. These are concrete gaps (the user explicitly asked about failures and timeouts), not hypothetical abstractions. The question for Milestone 2 is how much to add — I propose the minimum below.

---

## 3. State Schema and Dependency Injection

### Flaw 6 — No error/status field in WorkflowState
```python
class WorkflowState(TypedDict):
    requirement: str
    plan: str
    implementation: str
```

There is no field for errors, status, or metadata. If an agent fails, there's nowhere in state to record what went wrong. The presence of `implementation` is the only "done" signal, which is fragile — a failed or partial result would also populate the field.

### Flaw 7 — No input validation in Brahma
`Brahma.run()` accepts any string (or non-string) as `requirement` without validation:
- Empty string → Maya produces a plan for an empty requirement
- `None` → f-string converts to `"None"`, workflow proceeds silently

No validation, no guard. For a library that will be called programmatically, this is a concrete defect.

### Flaw 8 — No agent validation in Brahma.__init__
`Brahma.__init__` accepts `design_agent` and `coding_agent` without verifying they satisfy `AgentBackend`. The `@runtime_checkable` decorator makes `isinstance` checks possible, but they're not used. Passing `None` as an agent would fail at runtime in the node function with an `AttributeError`, not at construction time.

### What's sufficient
The DI pattern itself — inject agents at `__init__`, call them in node functions — is sound. The structural protocol means mock agents are swappable without graph changes. This works. The gaps are in *robustness* (validation, error capture), not in the *pattern*.

**Severity of 6-8:** Medium. Flaw 6 is the most important — it blocks error handling in the orchestration layer.

---

## 4. Missing Negative-Path Tests and Error Handling

### Existing tests: all happy-path
Every test in the suite verifies successful execution:
- Maya returns a plan with the requirement
- Hanuman returns an implementation with the plan
- Brahma runs the sequential workflow end to end
- CLI processes a requirement and prints output

### Missing tests (concrete, not hypothetical):

| # | Missing Test | Risk |
|---|-------------|------|
| 1 | Agent raises an exception | Workflow crashes with unhandled exception |
| 2 | Agent returns empty string | Silently produces empty downstream output |
| 3 | Empty requirement (`""`) | Workflow proceeds with meaningless state |
| 4 | `None` as requirement | `None` converted to string, proceeds silently |
| 5 | `None` as an agent in Brahma | `AttributeError` at runtime, not at construction |
| 6 | CLI with no arguments | Not tested — argparse exits with code 2, untested |
| 7 | Agent execution takes long / hangs | No timeout, test would hang |

**Severity:** Medium. Tests 1-5 are the most important — they cover real failure modes that will occur with non-mock agents.

---

## 5. Reproducibility of the Project Environment

### What's good
- `uv.lock` exists (252KB) and is in sync with `pyproject.toml` (`uv lock --check` passes)
- `.python-version` pins to `3.12`
- `uv tree` resolves cleanly — 45 packages, no conflicts

### Flaw 9 — No version control (git)
No `.git/` directory exists. No `.gitignore`. Without version control:
- Cannot track changes, rollback, or audit
- `uv.lock` is not committed — anyone cloning the folder has no lock file
- No CI can run tests on push

### Flaw 10 — No `.gitignore`
If git is initialized, `.venv/`, `__pycache__/`, `.pytest_cache/` would be tracked. These should be ignored.

### Flaw 11 — Wide `requires-python` range
`pyproject.toml` specifies `requires-python = ">=3.11,<3.15"`, spanning Python 3.11 through 3.14. The `.python-version` pins 3.12, and tests only run on 3.12. The project claims to support 3.11+ but doesn't test on those versions. Either narrow the range or add CI for each supported version.

### Flaw 12 — Unused `sys` import in `cli.py`
`import sys` is present but never referenced in `cli.py`. Dead import.

**Severity of 9-12:** Low for 12 (cosmetic), Medium for 9 (no git is a process gap), Low for 10-11 (easy fixes).

---

## Summary of Concrete Design Flaws

| # | Flaw | Severity | Area |
|---|------|----------|------|
| 1 | Dead `AgentBackend` import in Maya and Hanuman | Low | Separation |
| 2 | `run() -> str` cannot convey failure | Medium | Protocol |
| 3 | No error handling in node functions | Medium | Protocol |
| 4 | No timeout mechanism | Medium | Protocol |
| 5 | `context: dict` is unstructured | Low | Protocol |
| 6 | No error/status field in WorkflowState | Medium | State |
| 7 | No input validation in Brahma.run | Medium | State |
| 8 | No agent validation in Brahma.__init | Low | State |
| 9 | No git repository | Medium | Reproducibility |
| 10 | No .gitignore | Low | Reproducibility |
| 11 | Wide requires-python range, untested versions | Low | Reproducibility |
| 12 | Unused `sys` import in cli.py | Low | Reproducibility |

---

## Proposed Changes for Milestone 2 (for approval)

These are minimal changes addressing concrete gaps only. No hypothetical abstractions.

### A. AgentBackend protocol — return a result, not a bare string

Replace `str` return with a small result type that carries success/failure:

```python
@dataclass
class AgentResult:
    success: bool
    output: str
    error: str | None = None
```

This lets node functions check `result.success` and record errors in state. Mock agents return `AgentResult(success=True, output=...)`. Real agents return `AgentResult(success=False, error=...)` on failure. No timeout abstraction yet — add it when there's a concrete agent that needs it.

### B. WorkflowState — add an error field

```python
class WorkflowState(TypedDict):
    requirement: str
    plan: str
    implementation: str
    error: str  # "" if no error; populated on agent failure
```

Node functions catch exceptions, set `error`, and return it in state. The workflow can still complete — the error is in state for the caller to inspect.

### C. Node functions — catch exceptions, record errors in state

```python
def _maya_node(self, state: WorkflowState) -> dict:
    try:
        result = self.design_agent.run(state["requirement"], dict(state))
        return {"plan": result.output, "error": result.error or ""}
    except Exception as e:
        return {"plan": "", "error": f"Maya failed: {e}"}
```

### D. Brahma — validate inputs at construction and in run()

- `__init__`: `isinstance` check on both agents (uses `@runtime_checkable`)
- `run()`: reject empty or `None` requirements

### E. Tests — add negative-path coverage

- Agent raises exception → state captures error, workflow completes
- Agent returns `AgentResult(success=False, ...)` → state captures error
- Empty requirement → Brahma rejects
- `None` agent → Brahma rejects at construction
- CLI with no arguments → argparse usage error

### F. Reproducibility fixes

- Initialize git repo, add `.gitignore` (`__pycache__/`, `.venv/`, `.pytest_cache/`)
- Remove dead `sys` import from `cli.py`
- Remove dead `AgentBackend` imports from `maya.py` and `hanuman.py`
- Narrow `requires-python` to `>=3.11,<3.13` (tested range) or add CI

### What I'm NOT proposing (no premature abstractions)

- No `ModelBackend` protocol (no LLM integration in M2)
- No timeout parameter on `AgentBackend.run()` (add when there's a real agent that needs it)
- No structured `context` type (keep `dict` until there's a concrete contract)
- No persistence, no conditional routing, no API layer
- No retry logic (add when a real agent has a concrete retry need)