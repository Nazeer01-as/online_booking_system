"""G5: capacity == available + active_hold_seats + confirmed_seats after EVERY operation."""
import asyncio
import random

from sqlalchemy import text

from tests.conftest import (
    TEST_TTL, assert_invariant, db_state, make_event_db, make_user, make_users, verify_engine,
)


async def test_g5_invariant_after_every_operation(client):
    org = make_user("ORGANIZER")
    cap = 20
    eid = make_event_db(org["id"], cap)
    u1, u2, u3 = make_user(), make_user(), make_user()
    check = lambda step: assert_invariant(eid, step)  # noqa: E731
    check("start")

    # hold creation
    h1 = (await client.post("/api/holds", json={"event_id": str(eid), "seat_count": 3}, headers=u1["headers"])).json()["hold_id"]
    s = check("hold1")
    assert s["available_seats"] == 17
    h2 = (await client.post("/api/holds", json={"event_id": str(eid), "seat_count": 4}, headers=u2["headers"])).json()["hold_id"]
    assert check("hold2")["available_seats"] == 13

    # hold cancellation (twice: second must not release again)
    assert (await client.delete(f"/api/holds/{h1}", headers=u1["headers"])).status_code == 200
    assert check("cancel hold1")["available_seats"] == 16  # 20 - 4 (h2 still held)
    assert (await client.delete(f"/api/holds/{h1}", headers=u1["headers"])).status_code == 409
    assert check("cancel hold1 again")["available_seats"] == 16

    # booking confirmation (no inventory change)
    r = await client.post(f"/api/holds/{h2}/confirm", headers={**u2["headers"], "Idempotency-Key": "g5-k2"})
    assert r.status_code == 201
    b2 = r.json()["booking_id"]
    s = check("confirm h2")
    assert s["available_seats"] == 16 and s["confirmed_seats"] == 4

    # a hold that will expire
    h3 = (await client.post("/api/holds", json={"event_id": str(eid), "seat_count": 5}, headers=u3["headers"])).json()["hold_id"]
    assert check("hold3")["available_seats"] == 11
    await asyncio.sleep(TEST_TTL + 1)
    s = check("after expiry")  # check() runs the worker first
    assert s["available_seats"] == 16 and s["active_hold_seats"] == 0

    # booking cancellation (twice)
    assert (await client.post(f"/api/bookings/{b2}/cancel", headers=u2["headers"])).status_code == 200
    s = check("cancel booking")
    assert s["available_seats"] == cap and s["confirmed_seats"] == 0
    assert (await client.post(f"/api/bookings/{b2}/cancel", headers=u2["headers"])).status_code == 409
    assert check("cancel booking again")["available_seats"] == cap

    # expired/cancelled holds can't come back to life
    for hid, u in ((h1, u1), (h2, u2), (h3, u3)):
        r = await client.post(f"/api/holds/{hid}/confirm", headers={**u["headers"], "Idempotency-Key": f"late-{hid}"})
        assert r.status_code == 409
    assert check("dead holds")["available_seats"] == cap


async def test_g5_concurrent_mixed_operations(client):
    rnd = random.Random(99)
    org = make_user("ORGANIZER")
    cap = 25
    eid = make_event_db(org["id"], cap)
    users = make_users(60)
    statuses: list[int] = []

    async def record(resp):
        statuses.append(resp.status_code)

    client.event_hooks["response"].append(record)

    async def actor(u, i):
        n = rnd.randint(1, 3)
        r = await client.post("/api/holds", json={"event_id": str(eid), "seat_count": n}, headers=u["headers"])
        if r.status_code != 201:
            return "rejected"
        hid = r.json()["hold_id"]
        action = rnd.choice(["confirm", "cancel", "confirm_cancel", "leave", "confirm_x3"])
        h = {**u["headers"], "Idempotency-Key": f"mix-{i}"}
        if action == "cancel":
            await client.delete(f"/api/holds/{hid}", headers=u["headers"])
        elif action.startswith("confirm"):
            reps = 3 if action == "confirm_x3" else 1
            rs = await asyncio.gather(*[client.post(f"/api/holds/{hid}/confirm", headers=h) for _ in range(reps)])
            bid = rs[0].json().get("booking_id")
            if action == "confirm_cancel" and bid:
                await asyncio.gather(
                    client.post(f"/api/bookings/{bid}/cancel", headers=u["headers"]),
                    client.post(f"/api/bookings/{bid}/cancel", headers=u["headers"]),
                )
        return action

    await asyncio.gather(*[actor(u, i) for i, u in enumerate(users)])
    # A deadlock / serialization failure / bug would surface as a 5xx; none may occur.
    assert len(statuses) >= len(users)
    assert not [c for c in statuses if c >= 500], sorted(set(statuses))
    assert set(statuses) <= {200, 201, 409}, sorted(set(statuses))
    s = assert_invariant(eid, "after concurrent mix")
    assert s["available_seats"] >= 0
    with verify_engine.connect() as c:
        dup = c.execute(text("SELECT count(*) FROM (SELECT hold_id FROM bookings GROUP BY hold_id HAVING count(*)>1) x")).scalar_one()
        assert dup == 0


async def test_g5_availability_endpoint_matches_database_and_never_mutates(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 100)
    u = make_user()
    h = (await client.post("/api/holds", json={"event_id": str(eid), "seat_count": 10}, headers=u["headers"])).json()["hold_id"]
    await client.post(f"/api/holds/{h}/confirm", headers={**u["headers"], "Idempotency-Key": "av"})
    u2 = make_user()
    await client.post("/api/holds", json={"event_id": str(eid), "seat_count": 5}, headers=u2["headers"])

    before = db_state(eid)
    av = (await client.get(f"/api/events/{eid}/availability", headers=u["headers"])).json()
    assert av == {
        "event_id": str(eid), "capacity": 100, "available_seats": 85,
        "active_held_seats": 5, "confirmed_booked_seats": 10, "total_allocated": 15,
    }
    for _ in range(5):
        await client.get(f"/api/events/{eid}/availability", headers=u["headers"])
        await client.get("/api/events", headers=u["headers"])
    assert db_state(eid) == before  # browsing never changes inventory


async def test_g5_reconciliation_detects_logs_and_safely_repairs(client, caplog):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 10)
    u = make_user()
    await client.post("/api/holds", json={"event_id": str(eid), "seat_count": 3}, headers=u["headers"])

    rep = (await client.get("/api/admin/reconciliation", headers=org["headers"])).json()
    mine = [r for r in rep if r["event_id"] == str(eid)][0]
    assert mine["consistent"] and mine["discrepancy"] == 0

    # Corrupt the counter out-of-band (simulating a bug / manual SQL).
    with verify_engine.begin() as c:
        c.execute(text("UPDATE events SET available_seats = 2 WHERE id=:e"), {"e": eid})

    rep = (await client.get("/api/admin/reconciliation", headers=org["headers"])).json()
    mine = [r for r in rep if r["event_id"] == str(eid)][0]
    assert not mine["consistent"]
    assert mine["counter_available_seats"] == 2 and mine["expected_available_seats"] == 7
    assert mine["discrepancy"] == -5
    # Detection is read-only: it did not silently fix anything.
    assert db_state(eid)["available_seats"] == 2
    await client.get(f"/api/events/{eid}/availability", headers=u["headers"])
    assert db_state(eid)["available_seats"] == 2

    fix = (await client.post(f"/api/admin/reconciliation/{eid}", headers=org["headers"])).json()
    assert fix == {"event_id": str(eid), "changed": True, "before": 2, "after": 7, "expected_available_seats": 7}
    assert_invariant(eid, "after repair")
    again = (await client.post(f"/api/admin/reconciliation/{eid}", headers=org["headers"])).json()
    assert again["changed"] is False


async def test_g5_reconciliation_refuses_to_paper_over_overselling(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 4)
    u = make_user()
    h = (await client.post("/api/holds", json={"event_id": str(eid), "seat_count": 4}, headers=u["headers"])).json()["hold_id"]
    # Out-of-band corruption: records allocate 4 (hold) + 3 (rogue confirmed booking) > capacity 4.
    with verify_engine.begin() as c:
        c.execute(
            text("INSERT INTO holds (user_id,event_id,seat_count,status,expires_at) VALUES (:u,:e,3,'CONFIRMED',now())"),
            {"u": u["id"], "e": eid},
        )
        hid = c.execute(text("SELECT id FROM holds WHERE event_id=:e AND status='CONFIRMED'"), {"e": eid}).scalar_one()
        c.execute(
            text("INSERT INTO bookings (user_id,event_id,hold_id,seat_count,status,idempotency_key) VALUES (:u,:e,:h,3,'CONFIRMED','rogue')"),
            {"u": u["id"], "e": eid, "h": hid},
        )
    before = db_state(eid)["available_seats"]
    r = await client.post(f"/api/admin/reconciliation/{eid}", headers=org["headers"])
    assert r.status_code == 409 and r.json()["code"] == "OVER_ALLOCATED"
    assert db_state(eid)["available_seats"] == before  # untouched


async def test_g5_reconciliation_no_false_positives_under_live_churn(client):
    """Concurrent hold/confirm/cancel churn must never cause false reconciliation discrepancies."""
    rnd = random.Random(42)
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 60)
    users = make_users(20)
    done = asyncio.Event()
    discrepancies: list[dict] = []

    async def churn(u, idx):
        step = 0
        while not done.is_set():
            step += 1
            r = await client.post(
                "/api/holds", json={"event_id": str(eid), "seat_count": rnd.randint(1, 3)}, headers=u["headers"]
            )
            if r.status_code != 201:
                await asyncio.sleep(0.01)
                continue
            hid = r.json()["hold_id"]
            if step % 2 == 0:
                c = await client.post(
                    f"/api/holds/{hid}/confirm",
                    headers={**u["headers"], "Idempotency-Key": f"churn-{idx}-{step}"},
                )
                if c.status_code == 201:
                    await client.post(f"/api/bookings/{c.json()['booking_id']}/cancel", headers=u["headers"])
            else:
                await client.delete(f"/api/holds/{hid}", headers=u["headers"])

    async def poll_reconciliation():
        for _ in range(60):
            resp = await client.get("/api/admin/reconciliation", headers=org["headers"])
            assert resp.status_code == 200
            for row in resp.json():
                if row["event_id"] == str(eid) and (not row["consistent"] or row["discrepancy"] != 0):
                    discrepancies.append(row)
            await asyncio.sleep(0.01)
        done.set()

    await asyncio.gather(poll_reconciliation(), *[churn(u, i) for i, u in enumerate(users)])
    assert not discrepancies, f"False discrepancies under live churn: {discrepancies[:3]}"
    assert_invariant(eid, "after reconciliation churn")
