# Triveni — Architecture

## What Triveni Is

Triveni is the centralized LLM gateway for Vishwakarma. It provides a single, configured endpoint through which all Vishwakarma agents access LLM inference. Triveni is an infrastructure service — not an autonomous agent, and not a participant in Brahma's execution lifecycle.

## Current Architecture (Implemented)

Triveni is currently implemented as an **embedded gateway** (`EmbeddedTriveni`) using the LiteLLM Python SDK. It runs within the Vishwakarma Python process — no Docker container or separate HTTP service is required for native Python agents (Maya).

As of Milestone 2.3, Maya's production inference path routes through
Triveni via `TriveniMayaAgent` (`--maya triveni`). The legacy
`LLMMayaAgent` (`--maya llm`) is retained for backward compatibility
and regression testing but is documented as a legacy direct-provider
integration. The long-term objective is to deprecate direct provider
access and make Triveni the default production inference path.

A standalone Docker Compose deployment (`infrastructure/triveni/`) using LiteLLM Proxy is also available for deployments that prefer an external service.

## Planned HTTP Interface (Research Only — Not Implemented)

Research (Milestone 3.2) has identified a need for an HTTP interface to support external coding engines (e.g., Codex CLI). The proposed architecture is a lightweight FastAPI adapter that transparently proxies Responses API requests to OpenRouter while reusing existing Triveni components (`ProfileRegistry`, `CredentialResolver`).

**This is research only.** The FastAPI adapter has not been implemented and is not approved for production. See `docs/2026-11-30-milestone-3.2-triveni-research-revised.md` for details.

Both interfaces (embedded Python + HTTP) will eventually share:
- Model profiles (`ProfileRegistry`)
- Credential resolution (`CredentialResolver`)
- Provider restrictions
- Usage accounting
- Authorization
- Budget controls
- Audit logging
- Dharma policies

## Why Triveni Exists

Before Triveni, each LLM-powered agent (currently only `LLMMayaAgent`) managed its own provider credentials, model configuration, timeout settings, and error handling independently. As additional agents are introduced (LLM-powered Hanuman, future agents), this approach creates:

- **Credential duplication** — each agent needs the same API key configured separately.
- **Configuration drift** — timeout, retry, and model settings diverge across agents.
- **No centralized observability** — token usage and costs are scattered per-agent.
- **Tight coupling** — changing a model requires modifying agent source code.

Triveni solves this by centralizing provider connectivity, credentials, model profiles, and observability into one independently deployable service.

## How Triveni Differs from Brahma

| | Brahma | Triveni |
|---|---|---|
| **Role** | Workflow orchestrator | LLM gateway |
| **What it manages** | Agent execution lifecycle (Maya → Hanuman → END) | LLM provider connectivity, credentials, profiles |
| **What it knows about agents** | Everything — it calls their `run()` methods | Nothing — it serves LLM completions, not agent logic |
| **What it knows about LLMs** | Nothing — it calls agent functions, not APIs | Everything — it routes requests to providers |
| **Dependency direction** | Brahma depends on agents | Agents depend on Triveni (for LLM access) |
| **Execution** | LangGraph graph | LiteLLM Proxy in Docker |

Brahma and Triveni operate at different layers. Brahma orchestrates *what agents do*. Triveni manages *how agents talk to LLMs*. They never communicate directly.

## Architecture Diagram

```
                 Brahma (LangGraph)
                    |
        +-----------+-----------+
        |           |           |
       Maya      Hanuman    Future Agents
        |           |           |
        +-----------+-----------+
                    |
                 Triveni (LiteLLM Proxy, port 4000)
                    |
        +-----------+-----------+
        |           |           |
    OpenRouter    OpenAI     Other Providers
```

## LLM Profiles

A profile is a named LLM configuration that abstracts the underlying provider and model. Agents request a profile by name; Triveni resolves the profile to the actual provider, model, credentials, and parameters.

### Current Profiles

| Profile | Consumer | Model | Max tokens | Timeout | Retries |
|---------|----------|-------|-----------|---------|---------|
| `architect` | Maya | `openrouter/z-ai/glm-5.2` | 4096 | 60s | 0 |
| `coding` | Hanuman (future) | `openrouter/z-ai/glm-5.2` | 8192 | 120s | 0 |
| `economical` | Future agents | `openrouter/z-ai/glm-5.2` (placeholder) | 2048 | 60s | 0 |

### How Profiles Work

Agents call Triveni using profile names:

```python
# Agent code uses profile name, not provider model ID
response = client.chat.completions.create(
    model="architect",       # profile name
    messages=messages,
)
```

Triveni's `config.yaml` maps `architect` → `openrouter/z-ai/glm-5.2`. Changing the model behind a profile only requires editing `config.yaml` — no agent source code changes.

### Profile Changes Require Restart

Profile configuration changes (adding profiles, changing models, updating parameters) require a Triveni service restart:

```bash
cd infrastructure/triveni
docker compose restart triveni
```

This is a limitation of file-based configuration. Dynamic profile management APIs are out of scope for this milestone.

## Provider Credential Management

### How Credentials Are Configured

Credentials live exclusively in `infrastructure/triveni/.env`, which is:

- Not committed to Git (listed in `.gitignore`)
- Loaded by Docker Compose via `env_file`
- Referenced in `config.yaml` via `os.environ/<VARIABLE_NAME>`

No credentials are hardcoded in `config.yaml`, source code, or documentation.

### Current Credentials

| Variable | Purpose | Required |
|----------|---------|----------|
| `OPENROUTER_API_KEY` | OpenRouter inference API key | Yes |
| `TRIVENI_MASTER_KEY` | Triveni administrative key | Yes |

### Adding a New Provider

1. Add the provider's API key to `.env`:
   ```
   OPENAI_API_KEY=sk-...
   ```

2. Add a profile in `config.yaml` referencing the new env var:
   ```yaml
   - model_name: architect-openai
     litellm_params:
       model: openai/gpt-6-luna
       api_key: os.environ/OPENAI_API_KEY
       max_tokens: 4096
       timeout: 60
       num_retries: 0
   ```

3. Restart Triveni:
   ```bash
   docker compose restart triveni
   ```

### File Permissions

- `.env` should be readable only by the current user.
- On Linux/macOS: `chmod 600 .env`
- On Windows: ensure the file is not in a shared or network-accessible directory.
- `.env` is listed in `.gitignore` and will not be committed.

## Authentication

### Master Key

The `TRIVENI_MASTER_KEY` is used for administrative access to Triveni. It is:

- Required in the `Authorization: Bearer <key>` header for all API calls.
- NOT assigned to agents — agents use scoped virtual keys (future milestone).
- NOT logged, NOT included in API responses, NOT in config files.

### Current State

In this milestone, the master key is the only authentication mechanism. All API calls require it in the `Authorization` header. Scoped agent-specific virtual keys are deferred — they require a database, which is out of scope.

**What has NOT been implemented:**
- Scoped agent authentication (virtual keys)
- Per-agent budget enforcement
- Per-agent usage tracking

### Rejection Behavior

- Requests without a valid `Authorization` header → 401 Unauthorized
- Requests with unknown profile names → 400 Bad Request (LiteLLM default)
- Requests with arbitrary model overrides → rejected (profiles are fixed in config)
- Automatic fallback is disabled (`num_retries: 0`, no fallback models configured)

## Observability

### What TrivenM Reports

When a request completes, LiteLLM returns usage data in the response:

| Field | Source | Description |
|-------|--------|-------------|
| Profile name | `model` in request | The profile the agent requested |
| Resolved model | Response `model` field | The actual provider model used |
| Input tokens | Response `usage.prompt_tokens` | Tokens consumed by the prompt |
| Output tokens | Response `usage.completion_tokens` | Tokens generated by the response |
| Total tokens | Response `usage.total_tokens` | Sum of input + output |
| Estimated cost | LiteLLM calculation | Estimated based on model pricing |
| Request duration | HTTP response time | Wall-clock time |

### Estimated vs Actual Cost

LiteLLM reports **estimated cost** based on the model's listed pricing. This is NOT the actual provider-reported cost, which may differ due to:

- Caching discounts (prompt caching)
- Batch pricing
- Rate limit credits
- Provider-specific billing adjustments

When cost information is unavailable (e.g., for a free model), Triveni reports it as unavailable, not zero.

### What Is NOT Logged

Triveni does not log:
- API keys or authorization headers
- Full prompts or user content
- Generated LLM responses or source code

LiteLLM's default logging (stdout) is kept minimal. No external logging services are configured.

### Observability Limitations

- No persistent usage history (in-memory only, no database)
- No per-agent usage tracking (no scoped keys yet)
- No budget enforcement
- No dashboards or web UI for usage inspection
- Estimated cost only — not actual provider-reported cost
- Request logs are ephemeral (lost on restart)

## Security Boundaries

### What Is Secured

- All inference requests require the master key
- Provider credentials are in `.env` (not in Git, not in config.yaml, not in logs)
- Triveni binds to `127.0.0.1` only — no external network access
- No arbitrary model/provider overrides — profiles are fixed in config
- Docker container has no database, no Redis, no external dependencies

### What Is NOT Secured (Yet)

- No scoped agent authentication (agents use the master key directly)
- No per-agent rate limiting or budgets
- No request auditing or persistent logging
- No TLS/HTTPS (local HTTP only)

## Deployment

### Prerequisites

- Docker Desktop (or Docker Engine + Compose) running on the host
- OpenRouter API key
- A generated Triveni master key

### Quick Start

```bash
cd infrastructure/triveni

# 1. Copy .env.example to .env and fill in credentials
cp .env.example .env
# Edit .env: set OPENROUTER_API_KEY and TRIVENI_MASTER_KEY

# 2. Start Triveni
docker compose up -d

# 3. Check health
curl http://127.0.0.1:4000/health/readiness

# 4. List configured profiles
curl -H "Authorization: Bearer $TRIVENI_MASTER_KEY" \
     http://127.0.0.1:4000/v1/models

# 5. Verify a profile routes correctly (does NOT make a paid call)
curl -H "Authorization: Bearer $TRIVENI_MASTER_KEY" \
     -H "Content-Type: application/json" \
     -d '{"model": "architect", "messages": [{"role": "user", "content": "test"}]}' \
     http://127.0.0.1:4000/v1/chat/completions
```

### Lifecycle Commands

```bash
# Start
docker compose up -d

# Stop
docker compose down

# Restart (required after config.yaml changes)
docker compose restart triveni

# Check health
curl http://127.0.0.1:4000/health/readiness

# View sanitized logs (no prompts or keys)
docker compose logs triveni

# List configured profiles
curl -H "Authorization: Bearer $TRIVENI_MASTER_KEY" \
     http://127.0.0.1:4000/v1/models
```

### How to Change a Model Behind a Profile

1. Edit `config.yaml`:
   ```yaml
   - model_name: architect
     litellm_params:
       model: openrouter/openai/gpt-6-luna  # changed model
       ...
   ```

2. Restart Triveni:
   ```bash
   docker compose restart triveni
   ```

No agent source code changes needed — agents still request `model="architect"`.

## Known Limitations

1. **No scoped agent authentication** — agents use the master key directly. Scoped virtual keys require a database, which is out of scope.
2. **No persistent usage history** — usage data is ephemeral (lost on restart).
3. **No dynamic profile management** — profiles are file-based, changes require restart.
4. **No per-agent budgets** — no rate limiting or cost enforcement per agent.
5. **Estimated cost only** — not actual provider-reported cost.
6. **No live provider connectivity validation** — this milestone does not make paid API calls.
7. **Local HTTP only** — no TLS/HTTPS.
8. **Single provider** — only OpenRouter is configured (extensible via config.yaml).

## Future Enhancement Opportunities

- Scoped agent virtual keys (requires database)
- Persistent usage tracking and dashboards
- Dynamic profile management API
- Per-agent budget enforcement and rate limiting
- Automatic model fallback (currently disabled)
- Multi-provider routing and load balancing
- TLS/HTTPS for local connections
- OpenRouter model discovery (`/v1/models` with wildcard)