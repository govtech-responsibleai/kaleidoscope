# Docker

## Services

| Service | Image | Port |
|---------|-------|------|
| `db` | postgres:16-alpine | 5432 (127.0.0.1 only) |
| `backend` | built from `backend/Dockerfile` | 8000 |
| `frontend` | built from `frontend/Dockerfile` | 3000 |

## Common Commands

```bash
docker compose up -d                  # start all services
docker compose down                   # stop and remove containers
docker compose down -v                # also wipe the postgres volume

docker compose logs -f backend        # stream backend logs
docker compose build --no-cache       # rebuild images from scratch

docker compose exec backend bash      # shell into backend container
docker compose exec db psql -U kaleidoscope kaleidoscope  # postgres shell
```

## Environment Variables

`backend/.env` is the one place for secrets and backend settings. Compose reads it for the `db` and `backend` services, and it fails to start when the file is missing. `frontend/.env` is optional and holds frontend settings. Compose does not use a root `.env` for secrets.

Set up `backend/.env` once before the first start:

```bash
cp backend/.env.example backend/.env            # then add your LLM API key
cd backend && python3 scripts/generate_secret.py >> .env && cd ..
```

The script appends random values for `JWT_SECRET_KEY`, `ADMIN_API_KEY`, `POSTGRES_PASSWORD`, `DATABASE_URL` and the first admin user (`SEED_ADMIN_USERNAME` and `SEED_ADMIN_PASSWORD`). Log in with username `admin` and the `SEED_ADMIN_PASSWORD` value from `backend/.env`.

The backend refuses to start when `JWT_SECRET_KEY`, `ADMIN_API_KEY` or the password in `DATABASE_URL` is missing, short, or a published example value. The error in `docker compose logs backend` names the setting.

`POSTGRES_PASSWORD` applies only when the `postgres_data` volume is first created. If you have a volume from an earlier version, do one of these:

- Keep the data: run `docker compose exec db psql -U kaleidoscope -c "ALTER USER kaleidoscope PASSWORD '<new password>'"` with the value from `backend/.env`.
- Start fresh: run `docker compose down -v`. This deletes all data.

### DEV_MODE

`DEV_MODE=true` in `backend/.env` is for your own machine only. The backend then starts with weak or missing secrets and logs a warning for each one. When `SEED_ADMIN_USERNAME` and `SEED_ADMIN_PASSWORD` are not set, it also creates the dev admin user (username `dev`, password `dev`). Never set `DEV_MODE` on a host that other people can reach.

## Dev Mode

For active development, run only the infra in Docker and the frontend locally:

```bash
docker compose up -d db backend   # db + backend in Docker (backend hot-reloads via bind mount)
cd frontend && npm run dev         # frontend locally with full hot reload
```

Frontend at `http://localhost:3000`, backend at `http://localhost:8000`.

## Rebuilding After Code Changes

Backend source is bind-mounted (`./backend/src:/app/src`) — Python changes reload automatically.

Frontend is **not** bind-mounted in the Docker service — use dev mode above for frontend changes. Full image rebuild otherwise:

```bash
docker compose build frontend
docker compose up -d frontend
```

Backend dependency changes (`pyproject.toml` / `uv.lock`) require a rebuild:

```bash
docker compose build backend
docker compose up -d backend
```

## Production

Use new random secrets for each deployment. Do not set `DEV_MODE`.

```bash
cd backend && python3 scripts/generate_secret.py
```

Put the output in `backend/.env` for a Compose deployment, or in your deployment environment. Airbase deploys do not use Compose. They read `backend/.env.default` at deploy time. That file is not in git and the operator owns it, so put `JWT_SECRET_KEY`, `ADMIN_API_KEY` and a `DATABASE_URL` with a strong password there.

`JWT_SECRET_KEY` also derives the key that encrypts stored target and provider secrets. If you change it, users must log in again and stored secrets must be entered again.

If an earlier version created the `dev` user in your database, delete that user or change its password on the Administration page.

## Corporate Proxy CA

The backend images install the proxy root CA from `backend/certs/Cloudflare_CA.crt`, so builds on the corporate network can reach HTTPS hosts. The build does not download the file. `backend/Dockerfile` has the command that updates it.
