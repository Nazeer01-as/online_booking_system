"""Test harness.

* Real PostgreSQL (TEST_DATABASE_URL). SQLite/mocks are never used.
* The API runs as a real uvicorn server with 2 worker PROCESSES, so concurrent requests really do
  arrive on independent DB connections from independent processes.
* Correctness is asserted from the database (independent SQLAlchemy engine), not from responses.
"""
import os
import socket
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, text

BACKEND = Path(__file__).resolve().parent.parent
TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://booking:booking_dev_pw@localhost:5432/booking_test"
)
TEST_TTL = 5  # seconds; short so expiry tests can really wait it out

# Must be set BEFORE any `app.*` import so the in-process worker/token helpers hit the test DB.
os.environ.update(
    DATABASE_URL=TEST_DB_URL,
    JWT_SECRET="test-secret-test-secret-test-secret-0123456789",
    HOLD_TTL_SECONDS=str(TEST_TTL),
    MAX_SEATS_PER_HOLD="10",
    RATE_LIMIT_ENABLED="false",
    ENABLE_SCHEDULER="false",
    CORS_ORIGINS="http://localhost:5173",
)
sys.path.insert(0, str(BACKEND))

from app.utils.security import create_access_token, hash_password  # noqa: E402
from app.workers.expiry import run_expiry_cycle  # noqa: E402

_sa_url = TEST_DB_URL.replace("postgresql://", "postgresql+psycopg://", 1)
verify_engine = create_engine(_sa_url, pool_size=5, max_overflow=5)  # independent of the app


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def base_url():
    env = os.environ.copy()
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True,
        capture_output=True,
    )
    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--workers", "2",
         "--log-level", "warning"],
        cwd=BACKEND, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(url + "/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.2)
    else:
        proc.terminate()
        raise RuntimeError("API server did not start")
    yield url
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture(scope="session", autouse=True)
def clean_database(base_url):
    """Start every run from empty tables (schema is created by alembic in base_url)."""
    with verify_engine.begin() as c:
        c.execute(text("TRUNCATE idempotency_records, bookings, holds, events, users CASCADE"))


@pytest.fixture
async def client(base_url):
    async with httpx.AsyncClient(
        base_url=base_url, timeout=60, limits=httpx.Limits(max_connections=200)
    ) as c:
        yield c


# ---------------------------------------------------------------- direct-DB helpers
def make_user(role: str = "USER", name: str = "Tester") -> dict:
    """Insert a user straight into the DB and mint a real JWT for it (fast, no argon2 per user)."""
    uid = uuid.uuid4()
    with verify_engine.begin() as c:
        c.execute(
            text("INSERT INTO users (id,name,email,password_hash,role) VALUES (:i,:n,:e,:p,:r)"),
            {"i": uid, "n": name, "e": f"{uid}@test.dev", "p": hash_password("password123"), "r": role},
        )
    return {"id": uid, "email": f"{uid}@test.dev", "headers": {"Authorization": f"Bearer {create_access_token(uid)}"}}


def make_users(n: int, role: str = "USER") -> list[dict]:
    return [make_user(role) for _ in range(n)]


def make_event_db(organizer_id, capacity: int, days: int = 30) -> uuid.UUID:
    eid = uuid.uuid4()
    with verify_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO events (id,organizer_id,event_name,description,venue,event_date,capacity,available_seats)"
                " VALUES (:i,:o,'Test Event','d','Hall',:d,:c,:c)"
            ),
            {"i": eid, "o": organizer_id, "d": datetime.now(timezone.utc) + timedelta(days=days), "c": capacity},
        )
    return eid


def db_state(event_id) -> dict:
    """Ground truth straight from the tables, using DB time for 'active'."""
    with verify_engine.connect() as c:
        row = c.execute(
            text(
                """
                SELECT e.capacity, e.available_seats,
                  COALESCE((SELECT SUM(seat_count) FROM holds h WHERE h.event_id=e.id
                            AND h.status='ACTIVE' AND h.expires_at > now()),0)::int AS active_hold_seats,
                  COALESCE((SELECT SUM(seat_count) FROM bookings b WHERE b.event_id=e.id
                            AND b.status='CONFIRMED'),0)::int AS confirmed_seats
                FROM events e WHERE e.id=:i
                """
            ),
            {"i": event_id},
        ).one()
    return dict(row._mapping)


def assert_invariant(event_id, context: str = ""):
    """capacity == available + active_hold_seats + confirmed_seats, plus 0 <= available <= capacity.

    Sweeps lapsed holds first (that is what the worker does). Retries a few times because a hold
    can lapse in the microseconds between the sweep and the read; a genuine accounting bug would
    persist across retries.
    """
    last = None
    for _ in range(4):
        run_expiry_cycle()
        s = db_state(event_id)
        last = s
        assert 0 <= s["available_seats"] <= s["capacity"], f"{context}: out of bounds {s}"
        if s["capacity"] == s["available_seats"] + s["active_hold_seats"] + s["confirmed_seats"]:
            return s
    raise AssertionError(f"{context}: inventory invariant violated: {last}")


def count(sql: str, **params) -> int:
    with verify_engine.connect() as c:
        return c.execute(text(sql), params).scalar_one()


def backdate_hold(hold_id):
    with verify_engine.begin() as c:
        c.execute(text("UPDATE holds SET expires_at = now() - interval '1 second' WHERE id=:i"), {"i": hold_id})
