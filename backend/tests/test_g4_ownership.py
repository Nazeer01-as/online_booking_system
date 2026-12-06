"""G4: users can never touch each other's records, and errors leak nothing."""
from tests.conftest import count, db_state, make_event_db, make_user


async def _setup(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 10)
    a, b = make_user(name="Alice Secret"), make_user(name="Bob")
    hold_a = (await client.post("/api/holds", json={"event_id": str(eid), "seat_count": 2}, headers=a["headers"])).json()["hold_id"]
    return org, eid, a, b, hold_a


def _no_leak(resp, a, hold_id):
    text = resp.text
    for secret in (str(a["id"]), a["email"], "Alice Secret", "Test Event"):
        assert secret not in text
    assert resp.status_code in (403, 404)


async def test_g4_user_b_cannot_confirm_cancel_or_read_user_a_hold(client):
    org, eid, a, b, hold_a = await _setup(client)
    before = db_state(eid)

    r = await client.post(f"/api/holds/{hold_a}/confirm", headers={**b["headers"], "Idempotency-Key": "b-key"})
    _no_leak(r, a, hold_a)
    r = await client.delete(f"/api/holds/{hold_a}", headers=b["headers"])
    _no_leak(r, a, hold_a)
    r = await client.get(f"/api/holds/{hold_a}", headers=b["headers"])
    _no_leak(r, a, hold_a)

    # Nothing changed.
    assert db_state(eid) == before
    assert count("SELECT count(*) FROM holds WHERE id=:h AND status='ACTIVE'", h=hold_a) == 1
    assert count("SELECT count(*) FROM bookings WHERE hold_id=:h", h=hold_a) == 0
    assert count("SELECT count(*) FROM idempotency_records WHERE user_id=:u", u=b["id"]) == 0

    # Owner still can.
    r = await client.post(f"/api/holds/{hold_a}/confirm", headers={**a["headers"], "Idempotency-Key": "a-key"})
    assert r.status_code == 201


async def test_g4_user_b_cannot_cancel_or_read_user_a_booking(client):
    org, eid, a, b, hold_a = await _setup(client)
    booking = (await client.post(f"/api/holds/{hold_a}/confirm", headers={**a["headers"], "Idempotency-Key": "k"})).json()
    bid = booking["booking_id"]
    before = db_state(eid)

    r = await client.post(f"/api/bookings/{bid}/cancel", headers=b["headers"])
    _no_leak(r, a, hold_a)
    r = await client.get(f"/api/bookings/{bid}", headers=b["headers"])
    _no_leak(r, a, hold_a)

    assert db_state(eid) == before
    assert count("SELECT count(*) FROM bookings WHERE id=:b AND status='CONFIRMED'", b=bid) == 1

    mine = (await client.get("/api/my-bookings", headers=b["headers"])).json()
    assert mine == {"holds": [], "bookings": []}


async def test_g4_cannot_replay_other_users_idempotency_key(client):
    org, eid, a, b, hold_a = await _setup(client)
    await client.post(f"/api/holds/{hold_a}/confirm", headers={**a["headers"], "Idempotency-Key": "shared-key"})
    r = await client.post(f"/api/holds/{hold_a}/confirm", headers={**b["headers"], "Idempotency-Key": "shared-key"})
    assert r.status_code in (403, 404)
    assert "booking_id" not in r.text


async def test_g4_user_id_in_body_is_ignored(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 10)
    a, b = make_user(), make_user()
    r = await client.post(
        "/api/holds",
        json={"event_id": str(eid), "seat_count": 1, "user_id": str(b["id"])},
        headers=a["headers"],
    )
    assert r.status_code == 201
    owner = count("SELECT count(*) FROM holds WHERE id=:h AND user_id=:u", h=r.json()["hold_id"], u=a["id"])
    assert owner == 1


async def test_g4_authentication_and_roles(client):
    org = make_user("ORGANIZER")
    other_org = make_user("ORGANIZER")
    user = make_user()
    eid = make_event_db(org["id"], 10)
    body = {"event_name": "X", "venue": "V", "event_date": "2030-01-01T10:00:00Z", "capacity": 5}

    assert (await client.get("/api/events")).status_code == 401
    assert (await client.get("/api/events", headers={"Authorization": "Bearer garbage"})).status_code == 401
    assert (await client.post("/api/holds", json={"event_id": str(eid), "seat_count": 1})).status_code == 401
    assert (await client.post("/api/events", json=body, headers=user["headers"])).status_code == 403
    assert (await client.put(f"/api/events/{eid}", json={"venue": "Z"}, headers=user["headers"])).status_code == 403
    # Another organizer cannot manage this organizer's event (and can't tell it exists).
    assert (await client.put(f"/api/events/{eid}", json={"venue": "Z"}, headers=other_org["headers"])).status_code == 404
    assert (await client.get("/api/admin/reconciliation", headers=user["headers"])).status_code == 403
    assert (await client.post(f"/api/admin/reconciliation/{eid}", headers=other_org["headers"])).status_code == 404
    assert count("SELECT venue FROM events WHERE id=:e AND venue='Hall'", e=eid) is not None
