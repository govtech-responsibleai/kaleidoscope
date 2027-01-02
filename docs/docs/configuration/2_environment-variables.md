---
sidebar_position: 3
title: Environment Variables
---

# Environment Variables

Kaleidoscope is configured via `backend/.env`. It is the one place for secrets. Docker Compose reads it for the database and backend services. Copy `backend/.env.example` and generate the secrets to get started:

```bash
cp backend/.env.example backend/.env
cd backend && python3 scripts/generate_secret.py >> .env
```

Airbase deploys do not use Compose. They read `backend/.env.default` at deploy time, so put the same secrets there.

## Database

```bash
POSTGRES_PASSWORD=<random>
DATABASE_URL=postgresql://kaleidoscope:<same random password>@db:5432/kaleidoscope

# Connection pool (defaults: 5 + 5). Optional — override only if your DB's
# per-role connection limit requires it.
DB_POOL_SIZE=5
DB_MAX_OVERFLOW=5
DB_POOL_TIMEOUT=30
```

When running with Docker, use `db` as the host (the container name). For local development without Docker, use `localhost`. Compose publishes the database port on `127.0.0.1` only.

`POSTGRES_PASSWORD` sets the Compose database password when the database volume is first created. The password in `DATABASE_URL` must match it. The backend refuses to start when that password is missing, shorter than 16 characters, or a published example value.

**Connection pool ceiling.** The pool opens at most `DB_POOL_SIZE + DB_MAX_OVERFLOW` connections. This ceiling **must stay at or below your database's per-role connection limit** — the limit is shared across every app replica using the same role, plus any migration or `psql` session. If the pool tries to exceed it, Postgres rejects new connections with `FATAL: too many connections` and requests fail with a `503`. Managed tiers can be low (some are capped at **10**). If you run multiple replicas, size the pool so `replicas × (DB_POOL_SIZE + DB_MAX_OVERFLOW)` stays under the limit with headroom. Scoring no longer holds a connection while waiting on LLM calls, so a small pool handles large evaluations fine.

## Authentication

```bash
JWT_SECRET_KEY=<random>
ADMIN_API_KEY=<random>
CREDENTIALS_ENCRYPTION_KEY=<random>
SEED_ADMIN_USERNAME=admin
SEED_ADMIN_PASSWORD=<random>
DEV_MODE=false
GOOGLE_CLIENT_ID=your-google-oauth-client-id.apps.googleusercontent.com
NEXT_PUBLIC_GOOGLE_CLIENT_ID=your-google-oauth-client-id.apps.googleusercontent.com
ALLOWED_EMAIL_DOMAINS=gov.sg,tech.gov.sg
SIGNUP_WHITELIST_PATH=backend/signup_whitelist.txt
```

`JWT_SECRET_KEY` signs auth tokens. `CREDENTIALS_ENCRYPTION_KEY` encrypts stored credentials and must be different from `JWT_SECRET_KEY`. `ADMIN_API_KEY` protects the admin API. `SEED_ADMIN_USERNAME` and `SEED_ADMIN_PASSWORD` can create the first admin user on startup. Google Sign-In is optional and requires both backend and frontend client ID variables plus `ALLOWED_EMAIL_DOMAINS`. `SIGNUP_WHITELIST_PATH` points to an editable email whitelist that enables self-signup; if the file is missing, self-registration is disabled.

`JWT_SECRET_KEY`, `ADMIN_API_KEY` and `CREDENTIALS_ENCRYPTION_KEY` must have 32 or more characters, and `SEED_ADMIN_PASSWORD` must have 12 or more. The backend refuses to start when one of them is missing, too short, or a published example value. Generate new values for each deployment with `python3 scripts/generate_secret.py` in `backend/`. If you change `JWT_SECRET_KEY`, users must log in again. To change `CREDENTIALS_ENCRYPTION_KEY`, follow the "Rotate Secrets" steps in `DOCKER.md`, or the stored credentials cannot be read. Run the backend as one process, because the login and QA run limits count in memory.

`DEV_MODE=true` is for your own machine only. The backend then starts with weak or missing secrets and logs warnings. When the seed variables are not set, it creates the dev admin user (username `dev`, password `dev`).

For full setup, including first login, Google Sign-In, creating users, and demo target seeding, see [Authentication](./2_authentication.md).

## Demo Target Seed

```bash
DEMO_TARGET_NAME=Demo Chatbot
DEMO_TARGET_AGENCY=GovTech Singapore
DEMO_TARGET_PURPOSE=A short description of what this demo chatbot helps users do.
DEMO_TARGET_TARGET_USERS=Describe the intended users for this demo chatbot.
DEMO_TARGET_ENDPOINT=https://example.com/chat
DEMO_TARGET_RESPONSE_PATH=answer
DEMO_TARGET_RETRIEVED_CONTEXT_PATH=sources
DEMO_TARGET_BODY_TEMPLATE={"question":"{{prompt}}"}
DEMO_TARGET_HEADERS={"Content-Type":"application/json","X-API-Key":"<secret-from-private-env>"}
```

These variables configure the optional starter target created for new users (Google Sign-In and self-signup). They only apply when `DEMO_TARGET_ENDPOINT` is set. See [Authentication](./2_authentication.md#initial-demo-target-for-new-users) for details.

## Private Target Addresses

```bash
ALLOW_PRIVATE_TARGETS=false
```

By default (`ALLOW_PRIVATE_TARGETS=false`), target endpoints must use public addresses. Kaleidoscope refuses loopback, private, link-local, cloud metadata, and other reserved addresses. Set `ALLOW_PRIVATE_TARGETS=true` to allow these addresses, for example to test a chatbot on `localhost` or to evaluate a chatbot on an internal host. The same check applies to the `AZURE_API_BASE` and `OPENROUTER_API_BASE` provider URLs, which must also use `https://`. This setting turns off both checks. Turn it on only when the targets or provider gateways that you use are internal, because any user can then point a target or a personal provider URL at an internal address. See [Connect Your Target](./3_connect-your-target.md#allowed-endpoint-addresses).

## LLM Provider Keys

```bash
GEMINI_API_KEY=...
OPENAI_API_KEY=...
ANTHROPIC_API_KEY=...
# etc.
```

Keys set here become shared credentials available to all users. See [LLM Providers](./1_providers.md) for the list of default providers and their environment variables.

## LLM Concurrency & Throttling

These control how aggressively Kaleidoscope drives your target application and the judge models during large evaluations. The defaults are safe for most providers; tune them if you see transient overload or rate-limit errors (`ServiceUnavailableError`, HTTP 429/502/503) when running many questions at once.

```bash
LLM_MAX_CONCURRENT=3    # Max concurrent judge LLM calls per model (default 3)
LLM_NUM_RETRIES=5       # Judge-call retries on 429/5xx/timeout before failing (default 5)
LLM_TIMEOUT=120         # Per judge-call timeout in seconds (default 120)
BATCH_MAX_CONCURRENT_JOBS=3           # Questions processed in parallel, incl. the target call (default 3)
BATCH_MAX_CONCURRENT_CLAIMS=5         # Claims checked/scored in parallel per question (default 5)
BATCH_MAX_CONCURRENT_SCORERS_PER_JOB=2  # Rubric scorers in parallel per question (default 2)
```

Which knob to reach for depends on where the failure occurs (the error message names the stage):

- **Target application overloaded** (answer generation fails, often a `502` from your target): lower **`BATCH_MAX_CONCURRENT_JOBS`** — this bounds how many questions call your target at once. Target calls are retried automatically with jittered exponential backoff.
- **Judge model overloaded** (scoring fails): lower **`LLM_MAX_CONCURRENT`** and/or **`BATCH_MAX_CONCURRENT_CLAIMS`** so fewer judge calls run concurrently.
- **`LLM_TIMEOUT`** caps how long a single judge call can run. Keep it well below any load-balancer timeout.
- These are provider/target-facing throttles; they do not affect how many browser requests the UI makes.

## Extensions

```bash
KALEIDOSCOPE_EXTENSIONS=custom
```

Comma-separated list of connector extensions to load at startup. Each extension registers an additional connector type that appears as an option when configuring a target's endpoint. Leave empty if you only need the built-in HTTP connector.

Each extension is a Python module with a `register()` function that adds its connector to the registry. The README in [`backend/src/extensions/`](https://github.com/govtech-responsibleai/kaleidoscope/tree/main/backend/src/extensions) shows how to write a custom connector.

## Langfuse (Observability)

```bash
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=https://cloud.langfuse.com
```

When configured, all LLM calls made during scoring and generation are automatically traced in Langfuse. Optional - leave unset to disable.

## Log Level

```bash
LOG_LEVEL=INFO
```

Set to `DEBUG` to see per-call LLM request and response details. Useful for troubleshooting provider issues.

## Backend API URL

```bash
NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1
```

When running with Docker, the default `http://localhost:8000/api/v1` works for local development. For production, replace with your deployed backend URL (e.g. `https://api.your-domain.com/api/v1`).
