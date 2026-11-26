# Decision 03 — Milestone 1: Brahma, Maya, Hanuman

**Date:** 2026-11-25
**Status:** Approved & Implemented

## Decision
Implement Milestone 1 with three components:

1. **Brahma** — the central LangGraph orchestrator. Executes a simple sequential workflow: Maya → Hanuman → Final State. Uses dependency injection to receive agent backends.
2. **Maya** — a mock design agent. Receives a requirement string, returns a predefined implementation plan. Implements `AgentBackend` protocol.
3. **Hanuman** — a mock coding agent. Receives Maya's plan, returns a predefined implementation result. Implements `AgentBackend` protocol.

## Architecture
- **AgentBackend protocol** — minimal Python Protocol (structural subtyping) with `run(task: str, context: dict) -> str`. Any object with this signature satisfies the protocol.
- **Dependency injection** — Brahma receives `design_agent` and `coding_agent` at construction time. Nodes call the injected agents. Swapping mocks for real agents = passing different objects, no graph changes.
- **State** — `WorkflowState(TypedDict)` with `requirement`, `plan`, `implementation` fields. In-memory only.
- **Graph** — `StateGraph(WorkflowState)` with edges `START → maya → hanuman → END`.

## Constraints (out of scope for M1)
- No ModelBackend (no LLM integration)
- No real LLM calls
- No persistence (in-memory only)
- No conditional routing (simple sequential)
- No APIs or external integrations

## Deliverables
- Python library (src/ layout, `vishwakarma` package)
- Dedicated uv environment
- Minimal CLI (`vishwakarma` command)
- Unit tests (pytest)
- README.md