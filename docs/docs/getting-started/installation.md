---
sidebar_position: 2
title: Installation
---

# Installation

## Prerequisites

- **Docker Desktop** installed and running
- **Git** installed

## Clone and start

```bash
git clone https://github.com/govtech-responsibleai/kaleidoscope.git
cd kaleidoscope
cp backend/.env.example backend/.env
cd backend && python3 scripts/generate_secret.py >> .env && cd ..
docker compose up -d
```

Add at least one LLM API key, such as `GEMINI_API_KEY`, to `backend/.env`. The script adds random values for `JWT_SECRET_KEY`, `ADMIN_API_KEY`, `CREDENTIALS_ENCRYPTION_KEY`, the database password and the first admin user. The backend does not start without these secrets.

Wait for all containers to start. You can check status with:

```bash
docker compose ps
```

Once all services are healthy, open [http://localhost:3000](http://localhost:3000) in your browser. Sign in with username `admin` and the `SEED_ADMIN_PASSWORD` value from `backend/.env`, then start evaluating.

:::info Self-hosting?
If you're deploying Kaleidoscope for your team with shared secrets, review and edit the [provider catalog](https://github.com/govtech-responsibleai/kaleidoscope/blob/main/backend/src/common/llm/provider_catalog.yaml) and `backend/.env` file prior to deployment. Generate new secrets for each deployment and do not set `DEV_MODE`. See [LLM Providers](../configuration/1_providers.md) for the full reference.
:::
