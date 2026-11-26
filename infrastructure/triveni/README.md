# Triveni — Central LLM Gateway

**Sankalp se srishti. Ideas to inception.**

Triveni is the centralized LLM gateway for Vishwakarma. It runs as an independent local service via Docker Compose, providing:

- Centralized LLM provider connectivity (OpenRouter)
- Reusable, named LLM profiles (architect, coding, economical)
- OpenAI-compatible API for agent communication
- Centralized credential management via environment variables
- Basic token usage and cost observability

## Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop) (or Docker Engine + Compose)
- An [OpenRouter](https://openrouter.ai/) API key

## Setup

```bash
# 1. Copy .env.example to .env
cp .env.example .env

# 2. Edit .env — fill in your credentials
#    OPENROUTER_API_KEY=sk-or-v1-...
#    TRIVENI_MASTER_KEY=sk-triveni-...  (generate: python -c "import secrets; print('sk-triveni-' + secrets.token_urlsafe(32))")

# 3. Start Triveni
docker compose up -d

# 4. Verify health
curl http://127.0.0.1:4000/health/readiness

# 5. List configured profiles
curl -H "Authorization: Bearer $TRIVENI_MASTER_KEY" \
     http://127.0.0.1:4000/v1/models
```

## Lifecycle Commands

| Action | Command |
|--------|---------|
| Start | `docker compose up -d` |
| Stop | `docker compose down` |
| Restart (after config changes) | `docker compose restart triveni` |
| Check health | `curl http://127.0.0.1:4000/health/readiness` |
| View logs | `docker compose logs triveni` |
| List profiles | `curl -H "Authorization: Bearer $TRIVENI_MASTER_KEY" http://127.0.0.1:4000/v1/models` |

## Profiles

| Profile | Consumer | Model | Max tokens | Timeout |
|---------|----------|-------|-----------|---------|
| `architect` | Maya | `openrouter/z-ai/glm-5.2` | 4096 | 60s |
| `coding` | Hanuman (future) | `openrouter/z-ai/glm-5.2` | 8192 | 120s |
| `economical` | Future | `openrouter/z-ai/glm-5.2` (placeholder) | 2048 | 60s |

### Changing a Model

1. Edit `config.yaml` — change the `model:` field under the profile
2. Restart: `docker compose restart triveni`
3. No agent code changes needed — agents use profile names

### Adding a Provider

1. Add the provider's API key to `.env`
2. Add a profile in `config.yaml` referencing the new env var via `os.environ/<NAME>`
3. Restart: `docker compose restart triveni`

## Security

- `.env` is gitignored — never committed
- Port bound to `127.0.0.1` only — no external access
- Master key required for all API calls
- No credentials in config.yaml, logs, or API responses
- No automatic fallback or retries

## Architecture

See [docs/architecture/triveni.md](../../docs/architecture/triveni.md) for full architecture documentation.

## Tech Stack

- [LiteLLM Proxy](https://docs.litellm.ai/docs/proxy/quickstart) v1.108.17 (LTS, signed)
- Docker Compose
- OpenRouter as inference provider