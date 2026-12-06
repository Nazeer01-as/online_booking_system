# Architecture & Design

## 1. System architecture

```
 Browser (React + Vite + Tailwind)
        │  HTTPS, JWT in Authorization header
        ▼
 FastAPI (uvicorn)  ── routes → services → SQLAlchemy 2.0 (psycopg3, pooled)
        │                         │
        │   APScheduler (in-proc) │  expiry worker, every N seconds
        ▼                         ▼
 PostgreSQL  ← single source of truth (counters, holds, bookings, idempotency)
```

- **Routes** are thin: validate input, resolve the user from the JWT, call a service.
- **Services** own all transactions and inventory SQL. No inventory is ever held in memory.
- **Expiry worker** runs inside the API process but is stateless: it re-derives work from
  `holds.status/expires_at` each tick, so a restart loses nothing. Multiple instances are safe
  because every release is a conditional state transition.
- **Time authority** is the database clock (`now()`), never the app clock or the browser.

## 2. ERD

```
users 1───< events            (events.organizer_id → users.id)
users 1───< holds >───1 events
users 1───< bookings >───1 events
holds 1───0..1 bookings       (bookings.hold_id UNIQUE)
users 1───< idempotency_records >───0..1 bookings
```

## 3. Schema and constraints

| Table | Key columns | Constraints |
|---|---|---|
| users | id UUID PK, name, email, password_hash, role, created_at | `email` UNIQUE; role CHECK in (USER, ORGANIZER) |
| events | id, organizer_id FK, event_name, description, venue, event_date, capacity, available_seats, created_at, updated_at | CHECK capacity > 0; CHECK available_seats >= 0; CHECK available_seats <= capacity |
| holds | id, user_id FK, event_id FK, seat_count, status, expires_at, created_at, updated_at | CHECK seat_count > 0; status CHECK in (ACTIVE, CONFIRMED, EXPIRED, CANCELLED); index (status, expires_at); index (event_id, status) |
| bookings | id, user_id FK, event_id FK, hold_id FK, seat_count, status, idempotency_key, created_at, updated_at | `hold_id` UNIQUE; CHECK seat_count > 0; status CHECK in (CONFIRMED, CANCELLED) |
| idempotency_records | id, user_id FK, idempotency_key, request_fingerprint, response_status, booking_id FK nullable, created_at | UNIQUE (user_id, idempotency_key) |

The CHECK constraints on `events` are the last line of defence: even a buggy service cannot
drive inventory negative or above capacity.

## 4. Lifecycle

```
            POST /holds                     confirm (before expires_at)
 (none) ───────────────► HOLD:ACTIVE ───────────────────────────► HOLD:CONFIRMED + BOOKING:CONFIRMED
                          │      │                                         │
        DELETE /holds/id  │      │ expires_at passes (worker / lazy)       │ POST /bookings/id/cancel
                          ▼      ▼                                         ▼
                  HOLD:CANCELLED  HOLD:EXPIRED                     BOOKING:CANCELLED
```

Seats are subtracted from `events.available_seats` **once**, at hold creation. They are returned
**once**, on whichever transition leaves the "allocated" set: ACTIVE→CANCELLED, ACTIVE→EXPIRED,
or booking CONFIRMED→CANCELLED. Confirmation moves no inventory. A hold that is CONFIRMED stays
CONFIRMED when its booking is cancelled; the booking carries the cancelled state, and the
unique `hold_id` prevents re-confirming.

## 5. Concurrency-control strategy

1. **Atomic counter update** for allocation:
   `UPDATE events SET available_seats = available_seats - :n WHERE id = :id AND available_seats >= :n RETURNING id`.
   The row lock taken by UPDATE serialises competing requests; the predicate is re-evaluated
   after the lock is acquired (READ COMMITTED), so two requests cannot both pass the check.
2. **Same transaction** as the INSERT into holds; any failure rolls back both.
3. **Conditional state transitions** for every release:
   `UPDATE holds SET status='EXPIRED' WHERE id=:id AND status='ACTIVE' AND expires_at <= now() RETURNING seat_count`.
   Inventory is restored only for rows RETURNING'd, so the worker and request paths cannot
   double-release.
4. **Lock order**: event row → hold row(s) → booking row. All write paths follow it. Where a
   request starts from a hold id, the hold is read without a lock to learn the event id, the
   event is locked, then the hold is locked and re-validated.
5. **Lazy expiry** runs inside the same event-locked transaction before a new hold, so a request
   never sees stale inventory from holds that have already lapsed.
6. **Reads never mutate**. Availability is reported from the counter plus computed live sums;
   reconciliation is an explicit admin action.

## 6. Idempotency strategy

Confirm requires an `Idempotency-Key` header. The fingerprint is `sha256(user_id | hold_id | "confirm")`.

1. `INSERT INTO idempotency_records ... ON CONFLICT (user_id, idempotency_key) DO NOTHING RETURNING id`.
2. If inserted, this request owns the key: lock event → hold, validate, create booking, set hold
   CONFIRMED, write `booking_id`/`response_status` on the record, commit. A failure rolls the
   record back too, so a failed attempt does not burn the key.
3. If not inserted, a record exists. Because the owner's insert is uncommitted until it commits,
   a concurrent duplicate blocks on the unique index until the owner commits or rolls back,
   then sees the final state. Same fingerprint with a stored booking → return that booking;
   different fingerprint → 409.
4. `bookings.hold_id UNIQUE` is a second barrier: even with different keys, one hold yields at
   most one booking.

## 7. Folder structure

See the repository root: `backend/app/{models,schemas,routes,services,middleware,workers,utils}`,
`backend/migrations`, `backend/tests`, `frontend/src/{components,pages,services,context}`,
plus `docker-compose.yml`, `PROMPTS.md`, `README.md`, `render.yaml`, `frontend/vercel.json`.

## 8. Roadmap

1. Repo, Postgres, scaffold, models, Alembic migration
2. Auth (register/login/me, roles)
3. Events + availability
4. Holds (atomic) + expiry (worker + lazy)
5. Confirm + idempotency
6. Cancellation + ownership + my-bookings
7. Reconciliation (admin)
8. G1–G5 tests on real PostgreSQL
9. Frontend
10. Docs, deployment config; then deploy (needs user's Render/Vercel/Neon access)
