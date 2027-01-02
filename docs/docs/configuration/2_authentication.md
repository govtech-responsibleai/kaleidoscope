---
sidebar_position: 2
title: Authentication
---

# Authentication

Kaleidoscope supports password login for local development and team deployments. Google Sign-In is optional.

## First login

The backend needs `JWT_SECRET_KEY`, `ADMIN_API_KEY` and `CREDENTIALS_ENCRYPTION_KEY`. There are no default values. Generate them, with the database password and a first admin user, into `backend/.env`:

```bash
cd backend && python3 scripts/generate_secret.py >> .env
```

The script adds these lines with random values:

```bash
JWT_SECRET_KEY=<random>
ADMIN_API_KEY=<random>
CREDENTIALS_ENCRYPTION_KEY=<random>
SEED_ADMIN_USERNAME=admin
SEED_ADMIN_PASSWORD=<random>
```

Sign in at [http://localhost:3000](http://localhost:3000) with username `admin` and the `SEED_ADMIN_PASSWORD` value.

The backend refuses to start when `JWT_SECRET_KEY`, `ADMIN_API_KEY`, `CREDENTIALS_ENCRYPTION_KEY` or the database password is missing, shorter than the minimum, or a published example value. If `SEED_ADMIN_PASSWORD` is set, it must have 12 or more characters. Both seed variables must be set. The seed is idempotent: if the username already exists, Kaleidoscope does not recreate it or change its password.

### Dev mode

For local development on your own machine, you can set `DEV_MODE=true`. The backend then starts with weak or missing secrets and logs a warning for each one. When the seed variables are not set, it creates the dev admin user with username `dev` and password `dev`. Never set `DEV_MODE` on a host that other people can reach. If an earlier version created the `dev` user in a shared database, delete that user or change its password.

You can also create the first admin account with the admin API:

```bash
curl -X POST http://localhost:8000/api/v1/auth/admin/create-user \
  -H "Content-Type: application/json" \
  -H "X-Admin-Key: your-admin-key" \
  -d '{"username": "admin", "password": "your-long-password", "is_admin": true}'
```

## Password rules

Passwords for new accounts must have at least 12 characters. This applies to self-signup and to the admin create-user routes. There are no other composition rules. A shorter password gets a `422` response.

## Login attempt limit

The password login counts each attempt when it starts, before the password check. After 5 failed attempts for one username from one client IP in 15 minutes, or 20 failed attempts from one client IP in 15 minutes, the login returns `429 Too Many Requests` with a `Retry-After` header. The header gives the number of seconds to wait. A correct login clears the failed attempts for that username and IP, and it does not count toward the IP limit. Failed attempts from one client IP do not block the same username from other client IPs.

The counts are kept in the memory of the backend process. A restart clears them. If you run more than one backend process, each process keeps its own counts.

The limit uses the client IP that the backend sees. Behind a reverse proxy or load balancer, that IP is the proxy's address, so all users share one IP count. Then 20 failed logins from any users block every login for 15 minutes, and 5 failed logins for one username block that username for everyone.

To use the real client IP, the proxy must send `X-Forwarded-For`, and the backend must trust the proxy. Set `FORWARDED_ALLOW_IPS` in the backend environment to the proxy's IP addresses or CIDR ranges, separated by commas:

```bash
FORWARDED_ALLOW_IPS=10.0.0.0/8
```

Uvicorn reads this variable when it starts. The default is `127.0.0.1`, which trusts only a proxy on the same host. Use `*` only when clients cannot reach the backend directly, because a client can then set any IP in the header.

## Google Sign-In

Google Sign-In is optional. To enable it, create an OAuth 2.0 Client ID in Google Cloud Console, then set the same client ID for the backend and frontend.

In `backend/.env`:

```bash
GOOGLE_CLIENT_ID=your-google-oauth-client-id.apps.googleusercontent.com
ALLOWED_EMAIL_DOMAINS=gov.sg,tech.gov.sg
```

In `frontend/.env`:

```bash
NEXT_PUBLIC_GOOGLE_CLIENT_ID=your-google-oauth-client-id.apps.googleusercontent.com
```

Next.js puts `NEXT_PUBLIC_GOOGLE_CLIENT_ID` into the frontend bundle at build time. After you change it, rebuild the frontend with `docker compose build frontend`. Docker Compose does not read a root `.env` for these values. If an earlier setup kept `GOOGLE_CLIENT_ID`, `ALLOWED_EMAIL_DOMAINS` or `DEMO_TARGET_*` in a root `.env`, move them to `backend/.env`.

`ALLOWED_EMAIL_DOMAINS` is required for Google Sign-In. It uses exact domain matching, so `gov.sg` does not include `agency.gov.sg`. Leave it empty to reject all Google sign-ins.

When Google auth is not configured, password login still works. The frontend hides the Google Sign-In button when `NEXT_PUBLIC_GOOGLE_CLIENT_ID` is empty, and the backend rejects direct Google login calls when no allowed domains or backend client ID are configured.

Google-auth users are created on first successful sign-in. These accounts do not have passwords, so they must continue signing in with Google unless an admin creates a separate password-based account.

## Self-signup with an email whitelist

You can let invited users create their own password-based accounts without an admin, gated by an editable email whitelist file. This is independent of Google Sign-In — a whitelisted user signs up with an email and password and then logs in through the normal password form.

Point `SIGNUP_WHITELIST_PATH` at a plain-text file and add one invited email per line (blank lines and lines starting with `#` are ignored):

```bash
SIGNUP_WHITELIST_PATH=backend/signup_whitelist.txt
```

```text
# signup_whitelist.txt
alice@partner.org
bob@example.com
```

The file is re-read on every signup attempt, so you can add or remove emails while the app is running — no restart needed. Matching is case-insensitive on the full email address.

On the login page, invited users click **Sign up**, enter their email and a password, and are signed in immediately. New accounts are non-admin and receive the demo target (see below) just like Google users.

The signup password must have at least 12 characters.

Behaviour:

- Email not in the whitelist, or email already registered: the signup is rejected with `403` and one shared message. The message tells the user to sign in if they already have an account, or to contact the organiser for an invitation. The response is the same in both cases, so it does not show whether an email is invited or registered.
- Whitelist file missing or unreadable: **all** signups are rejected (fail closed) and the backend logs a warning that self-registration is disabled. Google Sign-In and password login are unaffected.

## Creating users

After signing in as an admin, open the Administration page to create password-based users from the UI.

You can also create users with the admin API:

```bash
curl -X POST http://localhost:8000/api/v1/auth/admin/create-user \
  -H "Content-Type: application/json" \
  -H "X-Admin-Key: your-admin-key" \
  -d '{"username": "alice", "password": "a-long-password", "is_admin": false}'
```

Set `"is_admin": true` only for users who should manage other accounts.

## Data ownership

Each target belongs to the user who created it. All data of a target also belongs to that user. This includes snapshots, personas, questions, answers, knowledge base documents, rubrics, judges, jobs, scores and annotations.

A regular user sees and changes only their own data. A request for another user's data returns `404 Not Found`, the same as for data that does not exist. Admin users can see the data of all users.

## Initial demo target for new users

You can automatically create a starter HTTP target for each new user — whether they arrive through Google Sign-In or self-signup — by setting `DEMO_TARGET_ENDPOINT` and the related `DEMO_TARGET_*` variables:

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

This only runs when `DEMO_TARGET_ENDPOINT` is set, and applies to users created through Google Sign-In and self-signup. Replace the example metadata, endpoint, response path, body template, and headers with values for your own demo target before sharing it with users.
