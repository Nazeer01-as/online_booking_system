# PROMPTS.md — development log

This file records what actually happened while building the system. Nothing here is invented:
where something is a design decision made up front (not a bug I hit), it says so.

## 1. Prompts used

There was a single driving prompt: the 18-phase "Production-Ready Limited-Capacity Event Booking
System" brief (stack, schema, hold/expiry/idempotency rules, G1–G5 tests, deployment, acceptance
criteria). Its **first task** asked for architecture, ERD, schema, lifecycle, concurrency and
idempotency strategy, folder structure and roadmap — delivered as `docs/ARCHITECTURE.md` before
any code was written. No other prompts were needed.

## 2. Mistakes, wrong assumptions and bugs actually encountered

| # | What went wrong | Where it was caught | Root cause | Fix |
|---|---|---|---|---|
| 1 | G2 test asserted the expiry worker returned exactly `5` released seats but got `35`. | First full test run. | **My test's assumption**, not the engine: the worker sweeps *every* event, so it also released seats from holds left over by earlier G1 tests in the shared test database. | Assert on the specific event's state (`available_seats` 5 → 10, hold row `EXPIRED`) instead of the global return value; truncate all tables at the start of each test session. Engine unchanged. |
| 2 | G5 sequence test expected `available_seats == 17` after cancelling hold 1; actual was `16`. | Second full test run. | **Arithmetic error in my test**: I forgot hold 2 (4 seats) was still active (20 − 4 = 16). The invariant check *inside* the same step had passed, i.e. the system was right. | Corrected the hard-coded expectations (16 / 16 / 16 / 11 / 16). |
| 3 | Mobile navbar rendered the nav links as a tall vertical column next to the logo. | Looking at the E2E screenshot (selectors had passed, so only a visual check found it). | Flex layout with `flex-1` on `<nav>` at 390px width. | `max-sm:order-last max-sm:basis-full` on the nav, `max-sm:ml-auto` on Sign out. Re-screenshotted. |
| 4 | First browser E2E run failed on a console error "Failed to load resource … 404". | Strict end-of-run assertion. | **Not conclusively diagnosed.** The first run did not record the failing URL. The next run, which logged every HTTP ≥ 400 response, saw none. Most likely the browser's automatic `/favicon.ico` request. | Added an inline favicon, attached the response/console monitors to *both* browser pages, and made the script fail on any ≥ 400 response or console error. 3 consecutive runs since were clean. I cannot prove the favicon was the cause. |

No bugs were found in the booking engine itself by the G1–G5 suite. That is only meaningful
because of the mutation check below.

## 3. Mutation check: do the tests really catch overselling?

I temporarily replaced the atomic `UPDATE … WHERE available_seats >= :n` (and the event lock) in
`create_hold` with the unsafe "read available, check in Python, write back" pattern (plus a 10 ms
pause) and re-ran the headline G1 test. Result: **100 of 100 concurrent requests received a seat on a
10-seat event** (`assert (100, 0) == (10, 90)` failed). The original code was restored
(`git status` clean). So the G1 test genuinely detects the race the brief warns about.

## 4. Architectural decisions

* **Single counter + conditional UPDATE** for inventory, in the same transaction as the hold INSERT.
  CHECK constraints (`available_seats >= 0`, `<= capacity`) are the backstop.
* **Lock order event → hold → booking** on every write path. Services first do an *unlocked* peek
  to learn the event id, lock the event, then lock and re-validate the hold.
* **Releases are conditional state transitions** (`WHERE status='ACTIVE' … RETURNING seat_count`);
  seats return only for rows the statement actually moved → exactly-once even with the worker, lazy
  expiry and cancellations racing.
* **Idempotency** = `INSERT … ON CONFLICT (user_id, key) DO NOTHING` as the *first* step. A concurrent
  duplicate blocks on the unique index until the winner commits or rolls back. A failed attempt rolls
  its claim back, so a rejected request does not burn the key. `bookings.hold_id UNIQUE` is a second barrier.
* **Database clock is the authority** (`clock_timestamp()` for expiry decisions, `now()` for
  reporting sums). The browser countdown uses the server-computed `remaining_seconds` on a monotonic clock.
* **TTL is server-side only**; clients cannot choose it.
* **Non-owned records return 404, not 403**, so ids can't be probed. Error bodies contain no foreign data (tested).
* **Browsing never repairs inventory.** Reads only perform *lazy expiry* (a legitimate ACTIVE→EXPIRED
  transition, only taking the event lock if something has lapsed). Counter-vs-records repair exists only
  as an explicit organizer action that refuses to run if records over-allocate capacity.
* **"Admin" = organizer for their own events** (the brief has only USER/ORGANIZER roles).
* **Sync SQLAlchemy + FastAPI threadpool** (simple, explicit transactions) rather than async.
* **Auth dependency uses its own short session** so no transaction leaks into the endpoint's session.

## 5. Database concurrency problems and how they are solved (design-time analysis)

These are the races identified up front and the mechanism that closes each; items marked ✔ are
exercised by a test, none were discovered as live bugs.

| Race | Mechanism | Test |
|---|---|---|
| Two requests read the same `available_seats` | Atomic conditional UPDATE under event row lock | ✔ G1 (6 parametrisations, 100 users) |
| Worker + API both expire the same hold | Conditional ACTIVE→EXPIRED transition; restore only on RETURNING rows | ✔ G2 race test |
| Duplicate confirm, same key, concurrent | Unique `(user_id, key)` + blocking `ON CONFLICT DO NOTHING` | ✔ G3 (25 concurrent) |
| Duplicate confirm, *different* keys | `bookings.hold_id UNIQUE` + conditional hold flip | ✔ G3 (20 concurrent) |
| Cancel booking twice / cancel hold twice | Conditional status transitions | ✔ G5 |
| Confirm racing the expiry of the same hold | `clock_timestamp()` check under event+hold locks; lapsed → rollback → expire | ✔ G2 |
| Deadlocks | Single consistent lock order | ✔ G5 concurrent mix asserts no 5xx and only 200/201/409 across ~200 requests (added after I noticed the first version did not check statuses) |

## 6. Test results (real runs)

Environment: PostgreSQL 16.15, Python 3.13, 2-process uvicorn server, independent verification connections.

* Full suite: **42 passed**, three consecutive runs after fix #1/#2: 111 s, 113.5 s, 112.3 s. No flakes.
* G1 headline: 100 concurrent users, capacity 10 → exactly 10 × 201, 90 × 409; DB shows `available_seats = 0`, 10 ACTIVE hold rows.
* G2: real 6 s wait for a 5 s TTL; worker restores 5 → 10; second sweep releases nothing more; User B then holds all 10.
* G3: first confirm 201, 10 replays 200 with the same booking id; 25 simultaneous same-key requests → one 201, 24 × 200, one booking row.
* G4: confirm / cancel-hold / cancel-booking / read by another user → 404 with no leaked ids, emails, names; DB unchanged.
* G5: invariant `capacity = available + active_hold_seats + confirmed_seats` verified from the tables after every step and after a 60-user concurrent mixed-operation phase; reconciliation detects an out-of-band corrupted counter, does not fix it on read, repairs it on explicit request, and refuses (409) when records exceed capacity.
* Browser E2E (headless Chrome, real API + Postgres): register → browse/search → hold → ticking countdown → page refresh resumes hold → **double-click** confirm yields one booking → cancel → hold expires with UI notice → organizer view on a 390 px viewport. 3 clean runs after the fix in #4.

## 7. Not done / not verified (honest status)

* **Deployment (Vercel / Render / Neon) has not been performed** — it needs the owner's accounts and secrets. Config is ready (`render.yaml`, `frontend/vercel.json`, README steps) but nothing is deployed and no public URL has been tested.
* **No GitHub push.** The repo is initialised locally with commits; pushing needs a remote and credentials.
* `Dockerfile` and `docker-compose.yml` are written but **could not be run here** (no Docker daemon in the sandbox). `requirements.txt` was verified in a fresh venv.
* Git history is coarser than the 12 suggested commits: foundational work was committed in larger groups.
* Rate limiting uses in-process memory (fine for one instance; needs Redis for several).
