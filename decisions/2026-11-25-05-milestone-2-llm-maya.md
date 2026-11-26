# Decision 05 — Milestone 2: LLM-Powered Maya

**Date:** 2026-11-25
**Status:** Implemented

## Decision
Replace mock Maya with a real LLM-powered design agent (`LLMMayaAgent`) using the OpenAI Python SDK + OpenRouter. Retain mock `MayaAgent` for deterministic testing. Keep Brahma and Hanuman unchanged.

## Implementation

### LLMMayaAgent (`agents/llm_maya.py`)
- Uses `openai.OpenAI` client pointed at OpenRouter (or any OpenAI-compatible endpoint)
- **Lazy client initialization** — client created in `run()`, not `__init__`, because OpenAI SDK v3.60.0 enforces credentials at construction time
- Makes exactly **one API call** per execution via `chat.completions.create()`
- **Zero retries** (`max_retries=0`)
- **60-second timeout** (default, configurable)
- **4096 max output tokens** (default, configurable)

### Configuration (env vars with constructor override)
| Parameter | Env Var | Default |
|-----------|---------|---------|
| model | `VISHWAKARMA_MODEL` | `z-ai/glm-5.2` |
| base_url | `VISHWAKARMA_BASE_URL` | `https://openrouter.ai/api/v1` |
| timeout | `VISHWAKARMA_TIMEOUT` | `60` |
| max_tokens | `VISHWAKARMA_MAX_TOKENS` | `4096` |
| api_key | `OPENROUTER_API_KEY` | (required for `--maya llm`) |

### System Prompt (`prompts/maya.md`)
- Loaded from packaged file at `src/vishwakarma/prompts/maya.md`
- Read at construction time via `Path(__file__).parent.parent / "prompts" / "maya.md"`
- Included in wheel package (under `src/vishwakarma/`)

### CLI (`cli.py`)
- `--maya mock|llm` option (default: `mock`)
- `mock`: uses `MayaAgent` (deterministic, no API calls)
- `llm`: uses `LLMMayaAgent` (requires `OPENROUTER_API_KEY`)
- Token usage printed when available (`agent.last_usage`)

### Error Handling
- Missing API key → `AgentResult(success=False, error="API key not set in OPENROUTER_API_KEY...")`
- `APITimeoutError` → `AgentResult(success=False, error="LLM request timed out")`
- `APIConnectionError` → `AgentResult(success=False, error="LLM connection failed")`
- `AuthenticationError` → `AgentResult(success=False, error="LLM authentication failed")`
- `APIError` → `AgentResult(success=False, error="LLM API error")`
- Generic `Exception` → `AgentResult(success=False, error="LLM request failed unexpectedly")`
- Empty response → `AgentResult(success=False, error="LLM returned empty response")`
- No choices → `AgentResult(success=False, error="LLM returned no choices")`
- **No raw exception messages** — only type name and safe category

### Brahma Exception Sanitization
- Changed `f"Maya raised {type(e).__name__}: {e}"` → `f"Maya raised {type(e).__name__}"`
- Changed `f"Hanuman raised {type(e).__name__}: {e}"` → `f"Hanuman raised {type(e).__name__}"`
- Raw exception messages (`{e}`) removed — could contain URLs, API keys, or other sensitive info

### Token Usage
- `agent.last_usage` dict: `prompt_tokens`, `completion_tokens`, `total_tokens`
- Set after each successful call; `None` on failure or when no usage data
- CLI prints usage when available
- No cost tracking infrastructure

### Tests
- 14 unit tests with mocked OpenAI client (no API calls)
- 1 integration test (skipped unless `VISHWAKARMA_INTEGRATION_TEST=1`)
- Test coverage: successful call, missing key, empty response, no choices, generic exception sanitized, system prompt loaded, defaults, env overrides, constructor overrides, zero retries, usage None, protocol satisfaction

## What Was Deferred
- ModelBackend protocol (premature — OpenAI SDK is the abstraction)
- Persistence (checkpointer, store)
- Streaming
- Retry logic beyond SDK defaults
- Cost tracking infrastructure
- Additional agents beyond Maya and Hanuman
- Tool execution / configuration frameworks
- Real Hanuman (future milestone)