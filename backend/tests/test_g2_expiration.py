"""G2: holds expire automatically and release inventory exactly once."""
import asyncio
import time
import uuid

import pytest

from app.config import get_settings
from app.database import SessionLocal
from app.workers.expiry import run_expiry_cycle, start_scheduler
from tests.conftest import (
    TEST_TTL, assert_invariant, backdate_hold, count, db_state, make_event_db, make_user, make_users,
)


async def _hold(client, user, eid, n):
    return await client.post("/api/holds", json={"event_id": str(eid), "seat_count": n}, headers=user["headers"])


async def test_g2_expiry_worker_releases_and_seats_reusable(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 10)
    a, b = make_user(), make_user()

    r = await _hold(client, a, eid, 5)
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "ACTIVE" and body["seat_count"] == 5
    assert 0 < body["remaining_seconds"] <= TEST_TTL
    hold_id = body["hold_id"]

    assert db_state(eid)["available_seats"] == 5
    av = (await client.get(f"/api/events/{eid}/availability", headers=a["headers"])).json()
    assert av["available_seats"] == 5 and av["active_held_seats"] == 5

    await asyncio.sleep(TEST_TTL + 1)  # let the TTL genuinely elapse

    # Before the worker runs, the counter has not been restored yet (nobody touched the event)...
    assert db_state(eid)["available_seats"] == 5
    released = run_expiry_cycle()  # ...the worker does it.
    # The worker is global (sweeps every event), so other tests' lapsed holds may be included in
    # the return value; assert on THIS event's state instead.
    assert released >= 5
    s = db_state(eid)
    assert s["available_seats"] == 10
    assert count("SELECT status FROM holds WHERE id=:i", i=hold_id) is not None
    assert count("SELECT count(*) FROM holds WHERE id=:i AND status='EXPIRED'", i=hold_id) == 1

    # Running the worker again must NOT release the same hold twice.
    run_expiry_cycle()
    run_expiry_cycle()
    assert db_state(eid)["available_seats"] == 10

    # All 10 seats can be allocated again, by User B.
    r = await _hold(client, b, eid, 10)
    assert r.status_code == 201
    assert db_state(eid)["available_seats"] == 0
    assert_invariant(eid, "G2")


async def test_g2_cannot_confirm_expired_hold(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 4)
    a = make_user()
    hold_id = (await _hold(client, a, eid, 2)).json()["hold_id"]
    await asyncio.sleep(TEST_TTL + 1)

    r = await client.post(f"/api/holds/{hold_id}/confirm", headers={**a["headers"], "Idempotency-Key": "k-expired"})
    assert r.status_code == 409 and r.json()["code"] == "HOLD_EXPIRED"
    assert count("SELECT count(*) FROM bookings WHERE hold_id=:h", h=hold_id) == 0
    # The rejected confirm itself persisted the expiry (lazy), so seats are back without the worker.
    assert db_state(eid)["available_seats"] == 4
    assert count("SELECT count(*) FROM holds WHERE id=:h AND status='EXPIRED'", h=hold_id) == 1
    # The failed attempt must not burn the idempotency key.
    assert count("SELECT count(*) FROM idempotency_records WHERE user_id=:u", u=a["id"]) == 0


async def test_g2_lazy_expiry_on_new_hold_without_worker(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 5)
    a, b = make_user(), make_user()
    assert (await _hold(client, a, eid, 5)).status_code == 201
    assert (await _hold(client, b, eid, 1)).status_code == 409  # sold out while held
    await asyncio.sleep(TEST_TTL + 1)
    r = await _hold(client, b, eid, 5)  # no worker ran; the request itself releases lapsed seats first
    assert r.status_code == 201
    assert_invariant(eid, "G2 lazy")


async def test_g2_lazy_expiry_on_availability_read(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 6)
    a = make_user()
    await _hold(client, a, eid, 4)
    await asyncio.sleep(TEST_TTL + 1)
    av = (await client.get(f"/api/events/{eid}/availability", headers=a["headers"])).json()
    assert av["available_seats"] == 6 and av["active_held_seats"] == 0


async def test_g2_worker_and_requests_race_never_double_release(client):
    """Backdate many holds, then hit worker threads + API reads + new holds simultaneously."""
    import concurrent.futures as cf

    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 30)
    users = make_users(15)
    ids = []
    for u in users:
        r = await _hold(client, u, eid, 2)
        assert r.status_code == 201
        ids.append(r.json()["hold_id"])
    assert db_state(eid)["available_seats"] == 0
    for h in ids:
        backdate_hold(h)

    loop = asyncio.get_running_loop()
    with cf.ThreadPoolExecutor(8) as pool:
        worker_futs = [loop.run_in_executor(pool, run_expiry_cycle) for _ in range(8)]
        http = [client.get(f"/api/events/{eid}/availability", headers=users[0]["headers"]) for _ in range(8)]
        results = await asyncio.gather(*worker_futs, *http)

    assert all(isinstance(x, int) for x in results[:8])
    s = db_state(eid)
    assert s["available_seats"] == 30, s  # exactly restored, not 60 (CHECK would also forbid >capacity)
    assert count("SELECT count(*) FROM holds WHERE event_id=:e AND status='EXPIRED'", e=eid) == 15
    assert_invariant(eid, "G2 race")


def test_g2_scheduler_runs_by_itself_and_recovers_after_restart():
    """No manual call: a freshly started scheduler finds holds that lapsed while 'down'."""
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 8)
    u = make_user()
    hold_id = uuid.uuid4()
    from tests.conftest import verify_engine
    from sqlalchemy import text

    with verify_engine.begin() as c:  # simulate: app crashed, hold lapsed meanwhile
        c.execute(text("UPDATE events SET available_seats = 3 WHERE id=:e"), {"e": eid})
        c.execute(
            text("INSERT INTO holds (id,user_id,event_id,seat_count,status,expires_at) "
                 "VALUES (:h,:u,:e,5,'ACTIVE', now() - interval '10 seconds')"),
            {"h": hold_id, "u": u["id"], "e": eid},
        )
    assert db_state(eid)["available_seats"] == 3

    sched = start_scheduler(1, SessionLocal)  # startup sweep => recovery
    try:
        deadline = time.time() + 5
        while time.time() < deadline and db_state(eid)["available_seats"] != 8:
            time.sleep(0.2)
        assert db_state(eid)["available_seats"] == 8
    finally:
        sched.shutdown(wait=False)
