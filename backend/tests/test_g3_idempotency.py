"""G3: idempotent confirmation."""
import asyncio

from tests.conftest import assert_invariant, count, db_state, make_event_db, make_user


async def _hold(client, user, eid, n=2):
    r = await client.post("/api/holds", json={"event_id": str(eid), "seat_count": n}, headers=user["headers"])
    assert r.status_code == 201, r.text
    return r.json()["hold_id"]


def _confirm(client, user, hold_id, key):
    return client.post(f"/api/holds/{hold_id}/confirm", headers={**user["headers"], "Idempotency-Key": key})


async def test_g3_same_key_ten_times_sequential(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 10)
    u = make_user()
    hold_id = await _hold(client, u, eid, 2)
    before = db_state(eid)["available_seats"]

    first = await _confirm(client, u, hold_id, "KEY123")
    assert first.status_code == 201 and first.headers["idempotent-replay"] == "false"
    booking_id = first.json()["booking_id"]

    for _ in range(10):
        r = await _confirm(client, u, hold_id, "KEY123")
        assert r.status_code == 200 and r.headers["idempotent-replay"] == "true"
        assert r.json()["booking_id"] == booking_id

    assert count("SELECT count(*) FROM bookings WHERE hold_id=:h", h=hold_id) == 1
    assert count("SELECT count(*) FROM bookings WHERE user_id=:u", u=u["id"]) == 1
    assert count("SELECT count(*) FROM idempotency_records WHERE user_id=:u", u=u["id"]) == 1
    assert db_state(eid)["available_seats"] == before  # confirm never touches inventory
    assert count("SELECT status FROM holds WHERE id=:h", h=hold_id) is not None
    assert count("SELECT count(*) FROM holds WHERE id=:h AND status='CONFIRMED'", h=hold_id) == 1
    assert_invariant(eid, "G3 seq")


async def test_g3_simultaneous_same_key(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 10)
    u = make_user()
    hold_id = await _hold(client, u, eid, 3)

    rs = await asyncio.gather(*[_confirm(client, u, hold_id, "KEY-SIM") for _ in range(25)])

    assert all(r.status_code in (200, 201) for r in rs), [(r.status_code, r.text) for r in rs if r.status_code not in (200, 201)]
    assert sum(r.status_code == 201 for r in rs) == 1  # exactly one request created it
    assert len({r.json()["booking_id"] for r in rs}) == 1
    assert count("SELECT count(*) FROM bookings WHERE hold_id=:h", h=hold_id) == 1
    assert count("SELECT count(*) FROM idempotency_records WHERE user_id=:u AND idempotency_key='KEY-SIM'", u=u["id"]) == 1
    assert_invariant(eid, "G3 sim")


async def test_g3_different_keys_same_hold_only_one_booking(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 10)
    u = make_user()
    hold_id = await _hold(client, u, eid, 2)
    rs = await asyncio.gather(*[_confirm(client, u, hold_id, f"distinct-{i}") for i in range(20)])
    assert sum(r.status_code == 201 for r in rs) == 1
    assert all(r.status_code in (201, 409) for r in rs)
    assert count("SELECT count(*) FROM bookings WHERE hold_id=:h", h=hold_id) == 1
    assert_invariant(eid, "G3 distinct")


async def test_g3_key_reuse_for_different_request_conflicts(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 10)
    u = make_user()
    h1, h2 = await _hold(client, u, eid, 1), await _hold(client, u, eid, 1)
    assert (await _confirm(client, u, h1, "SHARED")).status_code == 201
    r = await _confirm(client, u, h2, "SHARED")
    assert r.status_code == 409 and r.json()["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert count("SELECT count(*) FROM bookings WHERE hold_id=:h", h=h2) == 0
    assert count("SELECT count(*) FROM holds WHERE id=:h AND status='ACTIVE'", h=h2) == 1


async def test_g3_same_key_is_scoped_per_user(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 10)
    a, b = make_user(), make_user()
    ha, hb = await _hold(client, a, eid, 1), await _hold(client, b, eid, 1)
    ra, rb = await _confirm(client, a, ha, "SAME"), await _confirm(client, b, hb, "SAME")
    assert ra.status_code == rb.status_code == 201
    assert ra.json()["booking_id"] != rb.json()["booking_id"]


async def test_g3_missing_or_bad_key_rejected(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 10)
    u = make_user()
    hold_id = await _hold(client, u, eid, 1)
    r = await client.post(f"/api/holds/{hold_id}/confirm", headers=u["headers"])
    assert r.status_code == 400
    r = await _confirm(client, u, hold_id, "x" * 300)
    assert r.status_code == 400
    assert count("SELECT count(*) FROM bookings WHERE hold_id=:h", h=hold_id) == 0


async def test_g3_replay_after_booking_cancelled_returns_same_booking_not_new(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 10)
    u = make_user()
    hold_id = await _hold(client, u, eid, 2)
    b = (await _confirm(client, u, hold_id, "K-CANCEL")).json()
    assert (await client.post(f"/api/bookings/{b['booking_id']}/cancel", headers=u["headers"])).status_code == 200
    r = await _confirm(client, u, hold_id, "K-CANCEL")
    assert r.status_code == 200 and r.json()["booking_id"] == b["booking_id"] and r.json()["status"] == "CANCELLED"
    # A cancelled booking cannot be re-confirmed through its original hold with any key.
    r = await _confirm(client, u, hold_id, "K-NEW")
    assert r.status_code == 409
    assert count("SELECT count(*) FROM bookings WHERE hold_id=:h", h=hold_id) == 1
    assert_invariant(eid, "G3 cancel-replay")
