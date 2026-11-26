# Milestone 2 — Proposal: Real LLM-Powered Maya

**Date:** 2026-11-25
**Phase:** Milestone 2 (proposal only — no implementation)
**Status:** Awaiting approval

---

## 1. Environment Investigation

### Available LLM Infrastructure

| Component | Status | Details |
|-----------|--------|---------|
| OpenAI Python SDK | Installed (system) | v2.24.0 — supports `timeout`, `base_url`, `max_retries` |
| OpenAI SDK in project venv | **Not installed** | Need to add `openai` to `pyproject.toml` |
| OpenRouter API key | Available | Stored in Hermes `auth.json` credential pool under `openrouter` |
| Hermes config | Active | Provider: `openrouter`, Model: `z-ai/glm-5.2` |
| Claude Code CLI | **Not installed** | Not present on this machine |
| Codex CLI | **Not installed** | Not present on this machine |
| Ollama | **Not installed** | Not present on this machine |
| boto3 / AWS | Installed (system) | v1.42.89 — Bedrock possible but not configured |
| LangGraph | In project venv | v1.2.24 |

### Authentication Mechanism
The OpenRouter API key is stored in the Hermes `auth.json` credential pool. For Vishwakarma, the key should be read from the `OPENROUTER_API_KEY` environment variable — the standard mechanism for the OpenAI SDK and OpenRouter. No credentials should appear in config files, logs, or error messages.

---

## 2. Comparison: Three Approaches for Maya's Design Responsibilities

Maya's role: receive a requirement string, return an implementation plan string. This is a **text generation task** — one input, one output, no tool use, no file access, no iterative refinement.

### Option A: Direct LLM API Integration (Recommended)

Use the `openai` Python SDK (v2.24.0) with `base_url` pointed at OpenRouter. Make a single `chat.completions.create()` call with a system prompt and the user's requirement. Return the response text wrapped in `AgentResult`.

| Criterion | Rating |
|-----------|--------|
| Model independence | ✅ OpenRouter routes to 600+ models; `base_url` can point to any OpenAI-compatible endpoint |
| Configurable model | ✅ `model` parameter on the SDK call |
| System prompt | ✅ `messages` API — system + user messages |
| Timeout | ✅ SDK `timeout` parameter (float seconds) |
| Error handling | ✅ Catch `openai.APITimeoutError`, `openai.APIError`, generic `Exception` |
| Cost per call | ✅ Single API call — cheapest option |
| External dependencies | ✅ Python package only — no CLI tools needed |
| Output control | ✅ Full control over prompt, `max_tokens`, `temperature` |
| Credential safety | ✅ API key from env var, never in config/logs |

### Option B: Claude Code CLI

Claude Code is Anthropic's coding agent CLI — it runs its own agent loop with tool use, file access, and iterative refinement.

| Criterion | Rating |
|-----------|--------|
| Model independence | ❌ Tied to Anthropic models only |
| Configurable model | ❌ Only Claude models |
| System prompt | ⚠️ Possible via `--append-system-prompt` but not the primary interface |
| Timeout | ❌ No built-in timeout for the CLI invocation |
| Error handling | ⚠️ Subprocess exit codes — limited error detail |
| Cost per call | ❌ Multiple API calls per invocation (agent loop) — 5-20x more expensive |
| External dependencies | ❌ Requires Claude Code CLI installed + authenticated |
| Output control | ❌ Agent decides what to produce — not a simple text-in/text-out |
| Credential safety | ⚠️ Credentials managed by Claude Code, not by our code |

**Verdict: Not suitable for Maya.** Claude Code is a coding agent, not a design agent. It's designed to write and modify code, not to produce a text plan from a requirement. Using it for Maya would mean spawning a subprocess, parsing its output, and hoping it produces a plan instead of trying to write code. The cost would be 5-20x higher due to the multi-turn agent loop.

### Option C: Codex CLI

Codex CLI is OpenAI's coding agent CLI — same pattern as Claude Code but tied to OpenAI models.

| Criterion | Rating |
|-----------|--------|
| Model independence | ❌ Tied to OpenAI models only |
| Configurable model | ❌ Only OpenAI models |
| System prompt | ⚠️ Limited control |
| Timeout | ❌ No built-in timeout for the CLI invocation |
| Error handling | ⚠️ Subprocess exit codes |
| Cost per call | ❌ Multiple API calls per invocation (agent loop) |
| External dependencies | ❌ Requires Codex CLI installed + authenticated |
| Output control | ❌ Agent decides what to produce |
| Credential safety | ⚠️ Credentials managed by Codex, not by our code |

**Verdict: Not suitable for Maya.** Same issues as Claude Code. Both are coding agents, not design agents. Maya needs a single LLM call, not an agent loop.

### Summary

| | Direct API | Claude Code | Codex CLI |
|---|---|---|---|
| Fits Maya's task | ✅ Single text generation | ❌ Agent loop | ❌ Agent loop |
| Model independent | ✅ Any OpenRouter model | ❌ Anthropic only | ❌ OpenAI only |
| Installed | ✅ (system) | ❌ | ❌ |
| Cost per call | ~$0.007 | ~$0.05-0.15 | ~$0.05-0.15 |
| Timeout control | ✅ SDK parameter | ❌ | ❌ |
| Simplicity | ✅ One function call | ❌ Subprocess | ❌ Subprocess |

**Recommendation: Option A — Direct LLM API Integration via OpenAI SDK + OpenRouter.**

---

## 3. Proposed Implementation

### Design Principles
- **No ModelBackend protocol.** The OpenAI SDK already abstracts the model via `model` and `base_url` parameters. Adding a protocol would be premature — the only "backend" is the OpenAI SDK.
- **No new abstraction layers.** The `LLMMayaAgent` class directly uses the `openai` SDK. It's one class with one method.
- **Mock Maya unchanged.** `MayaAgent` stays as-is for deterministic tests. `LLMMayaAgent` is a new class alongside it.
- **Brahma and Hanuman unchanged.** Dependency injection means swapping agents is a constructor argument change — no graph or node changes.
- **API key from environment.** `OPENROUTER_API_KEY` env var. No credentials in config files, logs, or error messages.

### Proposed File Changes

**New files:**
- `src/vishwakarma/agents/llm_maya.py` — `LLMMayaAgent` class
- `tests/test_llm_maya.py` — tests for `LLMMayaAgent`

**Modified files:**
- `pyproject.toml` — add `openai>=2.0` to dependencies
- `src/vishwakarma/agents/__init__.py` — export `LLMMayaAgent`
- `README.md` — document `LLMMayaAgent` and configuration

**Unchanged files (no modifications needed):**
- `src/vishwakarma/agents/maya.py` — mock Maya stays as-is
- `src/vishwakarma/agents/base.py` — AgentBackend protocol stays as-is
- `src/vishwakarma/agents/hanuman.py` — Hanuman stays as-is
- `src/vishwakarma/graph.py` — Brahma stays as-is
- `src/vishwakarma/state.py` — WorkflowState stays as-is
- `src/vishwakarma/cli.py` — CLI stays as-is (for now)

### Proposed `LLMMayaAgent` Design

```python
# agents/llm_maya.py (conceptual — not implementing yet)

from openai import OpenAI, APITimeoutError, APIError
from .base import AgentResult

class LLMMayaAgent:
    """Maya — LLM-powered design agent.

    Receives a requirement, sends it to an LLM with a system prompt,
    and returns the LLM's implementation plan as an AgentResult.

    Uses the OpenAI SDK pointed at an OpenAI-compatible endpoint
    (OpenRouter by default). Model, system prompt, and timeout are
    configurable via constructor parameters.

    API key is read from the OPENROUTER_API_KEY environment variable
    (or a configurable env var). No credentials in config files.
    """

    def __init__(
        self,
        model: str = "z-ai/glm-5.2",
        base_url: str = "https://openrouter.ai/api/v1",
        system_prompt: str = "You are a software design agent. ...",
        timeout: float = 30.0,
        api_key_env: str = "OPENROUTER_API_KEY",
    ):
        self.model = model
        self.system_prompt = system_prompt
        self.timeout = timeout
        self._api_key_env = api_key_env
        self._client = OpenAI(
            base_url=base_url,
            api_key=os.environ.get(api_key_env, ""),
            timeout=timeout,
            max_retries=2,
        )

    def run(self, task: str, context: dict) -> AgentResult:
        try:
            completion = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": self.system_prompt},
                    {"role": "user", "content": task},
                ],
            )
            output = completion.choices[0].message.content
            if not output:
                return AgentResult(success=False, output="", error="LLM returned empty response")
            return AgentResult(success=True, output=output)
        except APITimeoutError:
            return AgentResult(success=False, output="", error="LLM request timed out")
        except APIError as e:
            return AgentResult(success=False, output="", error=f"LLM API error: {type(e).__name__}")
        except Exception as e:
            return AgentResult(success=False, output="", error=f"LLM error: {type(e).__name__}")
```

### Key Design Decisions

1. **OpenAI SDK, not a protocol.** The OpenAI SDK is the de facto standard for LLM API calls. OpenRouter, vLLM, Ollama, and most providers offer OpenAI-compatible endpoints. Using the SDK directly gives us model independence without an abstraction layer.

2. **Constructor configuration.** All parameters (model, base_url, system_prompt, timeout) are constructor arguments. No config file, no YAML, no DSL — just Python objects.

3. **API key from env var.** `OPENROUTER_API_KEY` by default, configurable via `api_key_env` parameter. The key is read at construction time and passed to the SDK. Never logged, never in error messages, never in config files.

4. **Error handling matches Milestone 1.2 pattern.** Catch specific exceptions (`APITimeoutError`, `APIError`) first, then generic `Exception`. Return `AgentResult(success=False, error=...)` with sanitized messages — type name only, no stack traces, no credentials.

5. **Mock Maya retained.** `MayaAgent` (mock) stays unchanged. Tests that need deterministic output use `MayaAgent`. Tests for `LLMMayaAgent` mock the OpenAI client or use a real API call (marked as integration tests).

6. **No CLI, no subprocess.** Maya is a Python class, not a subprocess wrapper. No external CLI tools, no process management, no stdout parsing.

### How Brahma Uses It

```python
# Before (Milestone 1.2 — mock agents)
brahma = Brahma(design_agent=MayaAgent(), coding_agent=HanumanAgent())

# After (Milestone 2 — real LLM Maya, mock Hanuman)
brahma = Brahma(design_agent=LLMMayaAgent(), coding_agent=HanumanAgent())
```

Brahma, the graph, the state, and the node functions don't change. The `AgentBackend` protocol is already satisfied by `LLMMayaAgent` (structural subtyping).

### Test Strategy for LLMMayaAgent

- **Unit tests** (no API key needed): Mock the OpenAI client, verify `run()` returns correct `AgentResult` on success, timeout, API error, and generic exception. Verify empty response handling.
- **Integration test** (requires API key): Make a real API call, verify a plan is returned. Marked with `@pytest.mark.skipif` when `OPENROUTER_API_KEY` is not set.

---

## 4. Estimated Operating Costs

### Per-Call Token Usage (Maya's design task)

| Component | Estimated Tokens |
|-----------|-----------------|
| System prompt | ~200-500 |
| User requirement | ~50-500 |
| Total input | ~250-1000 |
| Output (implementation plan) | ~500-2000 |
| **Typical call** | **~1000 input + ~1000 output** |

### Cost Per Call by Model (OpenRouter, USD per 1M tokens)

| Model | Input $/M | Output $/M | Cost per call | Notes |
|-------|-----------|-----------|---------------|-------|
| z-ai/glm-5.2 | $0.007 | $6.80 | ~$0.007 | Current Hermes default |
| z-ai/glm-5.2:free | $0 | $0 | $0.00 | Free tier, rate-limited |
| z-ai/glm-5.3-flash | $0.04 | $0.07 | ~$0.0001 | Fast, cheap |
| deepseek/deepseek-v4-flash | $0.04 | $0.30 | ~$$0.0003 | Budget option |
| openai/gpt-6-luna | $0.10 | $0.40 | ~$0.0005 | OpenAI budget |
| anthropic/claude-haiku-5.5 | $0.80 | $4.00 | ~$$0.005 | Anthropic budget |

### Monthly Cost Estimates

| Usage | Calls/day | Days/month | Total calls | GLM 5.2 | GLM 5.3 Flash |
|-------|-----------|------------|-------------|---------|---------------|
| Light testing | 10 | 22 | 220 | ~$1.50 | ~$0.02 |
| Development | 50 | 22 | 1,100 | ~$7.50 | ~$0.11 |
| Heavy use | 200 | 22 | 4,400 | ~$30 | ~$0.44 |

**Note:** GLM 5.2's pricing is asymmetric ($0.007 input, $6.80 output) — output tokens dominate the cost. Using GLM 5.3 Flash ($0.04/$0.07) or GLM 5.2 free reduces costs by ~100x. For development and testing, the free tier or Flash models are recommended.

### Comparison: Claude Code / Codex CLI Cost (if used instead)

| Approach | Cost per call | Reason |
|----------|---------------|--------|
| Direct API (GLM 5.2) | ~$0.007 | Single completion call |
| Direct API (GLM 5.3 Flash) | ~$0.0001 | Single completion call |
| Claude Code (Sonnet 5.5) | ~$0.05-0.15 | Multi-turn agent loop (5-20 API calls) |
| Codex CLI (GPT-6.1) | ~$0.05-0.15 | Multi-turn agent loop (5-20 API calls) |

Direct API is **7-1000x cheaper** per call depending on model choice, because it makes a single API call instead of running an agent loop.

---

## 5. What Stays Unchanged

| Component | Change? | Reason |
|-----------|---------|--------|
| `state.py` (WorkflowState) | No | State schema already has `status`, `error`, `failed_agent` |
| `agents/base.py` (AgentBackend) | No | Protocol already returns `AgentResult` |
| `agents/maya.py` (MayaAgent mock) | No | Retained for deterministic tests |
| `agents/hanuman.py` (HanumanAgent) | No | Still mock — replacing Hanuman is a future milestone |
| `graph.py` (Brahma) | No | Dependency injection — just pass a different agent |
| `cli.py` | No | CLI still uses default agents (for now) |
| `tests/test_graph.py` | No | Uses mock Maya — deterministic tests stay unchanged |
| `tests/test_maya.py` | No | Tests mock Maya — unchanged |

---

## 6. What Is Deferred

- No `ModelBackend` protocol (premature — the OpenAI SDK is the abstraction)
- No streaming (not needed for a single completion)
- No retry logic beyond SDK defaults (SDK already retries 2x)
- No token counting / cost tracking (add when there's a concrete need)
- No config file / YAML (constructor parameters are sufficient)
- No CLI integration for LLM Maya (separate from the library)
- No real Hanuman (future milestone)
- No persistence (future milestone)