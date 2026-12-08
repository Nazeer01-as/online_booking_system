# SeatSure — limited-capacity event booking

React + FastAPI + PostgreSQL. Seats are held temporarily (default 120 s), then confirmed with an
idempotent request. PostgreSQL is the single source of truth; correctness under concurrency is enforced
by atomic SQL, row locks, conditional state transitions and constraints — and verified by tests that run
against a real PostgreSQL server.

> Status: backend, frontend and tests are implemented and passing locally (see [Testing](#testing)).
> **Deployment has not been performed**; see [Deploying](#deploying) for the exact steps that need your accounts.
> Design notes: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). Development log: [`PROMPTS.md`](PROMPTS.md).

## Features

* Register / login (Argon2 + JWT), roles `USER` and `ORGANIZER`.
* Organizers create and manage events (capacity can't drop below already-allocated seats).
* Atomic seat holds with a visible countdown; confirm (idempotent) or cancel; auto-expiry via background worker **and** lazy expiry.
* My bookings: active holds, confirmed bookings, expired reservations, cancelled.
* Live availability, inventory reconciliation endpoints, organizer dashboard.

## Local setup

Requirements: Python 3.13, Node 22, PostgreSQL 16 (or `docker compose up db`).

```bash
# 1. database
createdb booking_db            # or use docker compose up db

# 2. backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env           # set DATABASE_URL and a JWT_SECRET (>= 32 chars)
alembic upgrade head
uvicorn app.main:app --reload  # http://localhost:8000/docs

# 3. frontend
cd ../frontend
cp .env.example .env           # VITE_API_URL=http://localhost:8000
npm install && npm run dev     # http://localhost:5173
```

Or everything at once: `docker compose up --build` (not run in the authoring sandbox — see PROMPTS.md §7).

### Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | – (required) | `postgres://`, `postgresql://` accepted; add `?sslmode=require` for Neon/Supabase |
| `JWT_SECRET` | – (required, ≥ 32 chars) | `python -c "import secrets;print(secrets.token_urlsafe(48))"` |
| `ACCESS_TOKEN_MINUTES` | 60 | JWT lifetime |
| `HOLD_TTL_SECONDS` | 120 | Hold lifetime (server-side only) |
| `MAX_SEATS_PER_HOLD` | 10 | Per-hold seat limit |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated allowed origins |
| `EXPIRY_INTERVAL_SECONDS` | 10 | Background sweep interval |
| `ENABLE_SCHEDULER` | true | Run the in-process expiry worker |
| `RATE_LIMIT_ENABLED` | true | 10/min on auth, 60/min on hold/confirm/cancel (per IP, in-memory) |
| `ALLOW_ORGANIZER_SIGNUP` | true | Set `false` in production; promote organizers with SQL |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | 5 / 5 | Connection pool |

## API

Interactive docs at `/docs`. All endpoints except register/login/health require `Authorization: Bearer <jwt>`. Identity always comes from the JWT; the API never accepts a user id.

| Method & path | Role | Notes |
|---|---|---|
| `POST /api/auth/register` · `POST /api/auth/login` · `POST /api/auth/admin/login` · `GET /api/auth/me` | public / any | register → 201; admin/login requires `ORGANIZER` |
| `POST /api/events` | organizer | 201 |
| `GET /api/events` | any | `search`, `available_only`, `upcoming_only`, `mine`, `limit`, `offset` |
| `GET /api/events/{id}` · `GET /api/events/{id}/availability` | any | availability returns counter + live held/booked sums |
| `PUT /api/events/{id}` | owning organizer | 409 if capacity < allocated or cancelled |
| `POST /api/events/{id}/cancel` | owning organizer | releases active holds, blocks new holds, keeps confirmed bookings |
| `GET /api/events/{id}/bookings` | owning organizer | attendee list for the event |
| `GET /api/config` | public | `max_seats_per_hold`, `hold_ttl_seconds`, `allow_organizer_signup` |
| `POST /api/holds` | any | `{event_id, seat_count}` → 201 `{hold_id, status, seat_count, expires_at, remaining_seconds}`; 409 insufficient seats |
| `GET /api/holds/{id}` · `DELETE /api/holds/{id}` | owner | cancel releases seats once |
| `POST /api/holds/{id}/confirm` | owner | **requires `Idempotency-Key`**; 201 first time, 200 + `Idempotent-Replay: true` on replay; 409 expired / key reused with a different request |
| `GET /api/my-bookings` · `GET /api/bookings/{id}` · `POST /api/bookings/{id}/cancel` | owner | |
| `GET /api/dashboard/summary` | any | dashboard counters |
| `GET /api/admin/bookings` | owning organizer | all user bookings across organizer's events (`search`, `status`, `event_id`) |
| `GET /api/admin/reconciliation` · `POST /api/admin/reconciliation/{event_id}` | owning organizer | report (read-only) / explicit repair |
| `GET /health` | public | DB connectivity |

Status codes: 200/201 success, 400 bad header, 401 unauthenticated, 403 wrong role, 404 not found *or not yours*, 409 conflict / insufficient seats / expired, 422 validation, 429 rate limited.

### Inventory reconciliation

`available_seats = capacity − Σ ACTIVE holds with expires_at > now() − Σ CONFIRMED bookings`.
`GET /api/admin/reconciliation` logs and reports every discrepancy without changing anything.
`POST /api/admin/reconciliation/{event_id}` recomputes under the event lock and updates only the counter; it
refuses with 409 `OVER_ALLOCATED` if the records themselves exceed capacity (that needs a human, not an automatic fix).

## Testing

```bash
createdb booking_test            # one-time; role/URL via TEST_DATABASE_URL
cd backend && pytest -q          # ~2 minutes (includes real TTL waits)
```

The harness applies the Alembic migration, starts a **real uvicorn server with 2 worker processes**,
fires concurrent HTTPX requests, and verifies results by querying PostgreSQL over *independent* connections.
No SQLite, no mocks. The test DB is truncated at the start of each run.

| Guarantee | File | Covers |
|---|---|---|
| G1 no overselling | `test_g1_no_overselling.py` | 100 users/10 seats and 5 other size mixes, mixed sizes, one user hammering |
| G2 expiry | `test_g2_expiration.py` | real TTL wait, worker, lazy expiry, worker-vs-API race, scheduler restart recovery |
| G3 idempotency | `test_g3_idempotency.py` | 10 sequential + 25 concurrent same-key, distinct keys, key reuse, per-user scoping |
| G4 ownership | `test_g4_ownership.py` | confirm/cancel/read of others' records, no data leak, roles |
| G5 reconciliation | `test_g5_reconciliation.py` | invariant after every operation + 60-user concurrent mix, repair/refusal |
| basics | `test_api_basics.py` | auth, validation, JWT tampering, capacity rules, my-bookings |

Latest result: **42 passed** (three consecutive runs, ~112 s each). Browser E2E (needs Chrome + Playwright):
`python e2e/ui_smoke.py` against a running API and `vite preview` on :5173.

## Deploying

Everything below needs **your** accounts and secrets — nothing has been deployed yet.

1. **Database (Neon or Supabase):** create a project, copy the connection string (use `sslmode=require`).
2. **Backend (Render):** *New → Blueprint* from this repo (uses `render.yaml`, root dir `backend`). Set
   `DATABASE_URL` (secret) and `CORS_ORIGINS` (your Vercel URL). `JWT_SECRET` is generated. Migrations run on start.
   Keep one instance (rate-limit counters are per process). On a free plan the service sleeps when idle; correctness is
   unaffected (lazy expiry covers it) but the first request after sleeping is slow.
3. **Frontend (Vercel):** import the repo, root directory `frontend`, framework Vite, env `VITE_API_URL=https://<your-render-url>`.
   `vercel.json` provides the SPA rewrite. Then add the Vercel URL to the backend's `CORS_ORIGINS` and redeploy.
4. **Verify on the public URLs:** `/health`, register, create event (organizer), hold → confirm → cancel, and run the
   reconciliation report. Set `ALLOW_ORGANIZER_SIGNUP=false` once you have your organizer accounts.

Never commit `.env` files; `.gitignore` excludes them and only `.env.example` templates are tracked.

## Security notes

Argon2id password hashing; JWT verified on every request with role re-read from the DB; parameterised queries only;
strict CORS allow-list; per-IP rate limits on auth and booking endpoints; structured JSON logs; safe 500s that never
expose internals; 404 for foreign records; secrets only from environment.

## Known limitations

* Rate limiting is in-process (use Redis or edge limits for multi-instance).
* No payments, seat maps, e-mail notifications or token refresh/revocation.
* Relies on PostgreSQL `READ COMMITTED` (the default) semantics.
* Organizer sign-up is open by default for demo convenience.
