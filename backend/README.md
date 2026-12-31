# Kaleidoscope Backend

FastAPI + SQLAlchemy + LiteLLM service for LLM evaluation — query generation, scoring, annotation, and metrics.

## Project Structure

```
backend/src/
  common/
    auth/           JWT auth (dependencies, routes, utils)
    config.py       Settings from environment variables
    connectors/     Base HTTP connector + registry
    database/
      connection.py SQLAlchemy setup
      models.py     ORM models
      repositories/ All DB CRUD — only layer allowed to touch the DB
      migrations/   Manual migration scripts (local test helpers only)
    llm/
      client.py     LiteLLM wrapper
      cost_tracker.py
      instrumentation.py  Langfuse OTEL callback
      provider_catalog.yaml  Provider + model definitions
    models/         Pydantic request/response schemas
    prompts/
      templates/    Jinja2 Markdown prompt templates
    services/       Shared services (export, rubric classification)
  extensions/       Optional connector extensions
  query_generation/ Personas, questions, answers, KB, web search
  scoring/          Claims, judge scoring, metrics, QA jobs
```

## API Reference

Full interactive docs at **http://localhost:8000/docs**.

## Authentication

- User logs in → receives a JWT token (expires after 3 days)
- Every request (except `/auth/login`, `/health`, `/docs`) requires `Authorization: Bearer <token>`
- Only holders of `ADMIN_API_KEY` can create users via `/auth/admin/create-user`

| Key | Purpose |
|-----|---------|
| `JWT_SECRET_KEY` | Signs and validates tokens (never leaves server) |
| `ADMIN_API_KEY` | Authorises user creation (sent as `X-Admin-Key` header) |
| `CREDENTIALS_ENCRYPTION_KEY` | Encrypts stored target and provider secrets (must differ from `JWT_SECRET_KEY`) |

There are no default values. Generate them, and the database password, into `backend/.env`:

```bash
cd backend && python3 scripts/generate_secret.py >> .env
```

At startup, `src/common/startup_checks.py` checks `JWT_SECRET_KEY`, `ADMIN_API_KEY`, `CREDENTIALS_ENCRYPTION_KEY`, the password in `DATABASE_URL` and `SEED_ADMIN_PASSWORD`. The backend refuses to start when one is missing, short, or a published example value. `DEV_MODE=true` lets it start with warnings, and creates the dev admin user (username `dev`, password `dev`) when `SEED_ADMIN_*` is not set. Use `DEV_MODE` only on your own machine.

**Create a user:**
```bash
curl -X POST http://localhost:8000/api/v1/auth/admin/create-user \
  -H "X-Admin-Key: <ADMIN_API_KEY>" \
  -H "Content-Type: application/json" \
  -d '{"username": "alice", "password": "pass123", "is_admin": false}'
```

## LLM Providers

Default model: `gemini/gemini-3.1-flash-lite-preview` (set in `src/common/config.py`).

**Override via env** (applies to all requests):
```bash
DEFAULT_LLM_MODEL=openai/gpt-5-mini
```

**Override per request**: pass `"model_used": "openai/gpt-5-mini"` in the request body.

Supported providers and their required env vars are in [`src/common/llm/provider_catalog.yaml`](src/common/llm/provider_catalog.yaml). Add your own provider entry there.

| Provider | Env var(s) |
|----------|-----------|
| Gemini | `GEMINI_API_KEY` |
| OpenAI | `OPENAI_API_KEY` |
| Anthropic | `ANTHROPIC_API_KEY` |
| Azure OpenAI | `AZURE_API_KEY` + `AZURE_API_BASE` |
| AWS Bedrock | `AWS_BEARER_TOKEN_BEDROCK` |
| OpenRouter | `OPENROUTER_API_KEY` |
| Fireworks | `FIREWORKS_AI_API_KEY` |

## Observability (Langfuse)

Set `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` to automatically trace all LLM calls via LiteLLM's OTEL callback. Set `LANGFUSE_BASE_URL` for a self-hosted instance, or leave unset for Langfuse cloud.

## Nemotron Personas

The persona sampler loads an NVIDIA Nemotron dataset on first use (lazy, cached to `~/.cache/huggingface/`). The dataset is controlled by `NEMOTRON_PERSONAS_DATASET` — see the root README for usage.

> **Docker builds**: the `Dockerfile` bakes the default Singapore dataset into the image at build time (downloaded into `HF_HOME`, then `HF_HUB_OFFLINE=1`) so the container never needs runtime egress to `huggingface.co`. Deploy environments without that egress would otherwise hang inside `load_dataset()` at request time. Only the default Singapore dataset is baked; changing `NEMOTRON_PERSONAS_DATASET` for a Docker deploy also requires updating the bake line in the `Dockerfile` and rebuilding.

Singapore and USA ship with native style templates that match their dataset schemas. Any other dataset falls back to a generic style sentence, and a warning is logged on first load naming the dataset. To add a style template for another country, update `STYLE_TEMPLATES` and `TEMPLATE_REQUIRED_COLUMNS` in [`src/query_generation/services/persona_sampler.py`](src/query_generation/services/persona_sampler.py).

## Tests

```bash
cd backend
uv run pytest tests/
uv run pytest tests/unit/ -m unit
uv run pytest tests/ --cov=src --cov-report=html
```
