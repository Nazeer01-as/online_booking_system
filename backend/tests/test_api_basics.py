"""Auth, validation, event management and lifecycle edge cases."""
import uuid
from datetime import datetime, timedelta, timezone

from tests.conftest import count, db_state, make_event_db, make_user

FUTURE = (datetime.now(timezone.utc) + timedelta(days=20)).isoformat()


async def test_register_login_me_and_password_hashing(client):
    email = f"{uuid.uuid4()}@test.dev"
    r = await client.post("/api/auth/register", json={"name": "Neo", "email": email, "password": "supersecret1"})
    assert r.status_code == 201
    assert r.json()["user"]["role"] == "USER" and "password" not in r.text
    # duplicate email
    r2 = await client.post("/api/auth/register", json={"name": "Neo", "email": email.upper(), "password": "supersecret1"})
    assert r2.status_code == 409
    # stored as argon2, never plaintext
    assert count("SELECT password_hash FROM users WHERE email=:e", e=email).startswith("$argon2")
    # login
    ok = await client.post("/api/auth/login", json={"email": email, "password": "supersecret1"})
    assert ok.status_code == 200
    token = ok.json()["access_token"]
    assert (await client.post("/api/auth/login", json={"email": email, "password": "wrong-password"})).status_code == 401
    assert (await client.post("/api/auth/login", json={"email": "nobody@test.dev", "password": "x"})).status_code == 401
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200 and me.json()["email"] == email


async def test_registration_validation(client):
    bad = [
        {"name": "A", "email": "not-an-email", "password": "longenough1"},
        {"name": "A", "email": "a@b.dev", "password": "short"},
        {"name": "  ", "email": "a@b.dev", "password": "longenough1"},
        {"name": "A", "email": "a@b.dev", "password": "longenough1", "role": "ADMIN"},
    ]
    for body in bad:
        r = await client.post("/api/auth/register", json=body)
        assert r.status_code == 422, body
        assert r.json()["code"] == "VALIDATION_ERROR"


async def test_expired_or_tampered_jwt_rejected(client):
    import jwt as pyjwt
    u = make_user()
    forged = pyjwt.encode({"sub": str(u["id"]), "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, "wrong-secret-wrong-secret-wrong-secret!", algorithm="HS256")
    assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"})).status_code == 401
    expired = pyjwt.encode({"sub": str(u["id"]), "exp": datetime.now(timezone.utc) - timedelta(hours=1)}, "test-secret-test-secret-test-secret-0123456789", algorithm="HS256")
    assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"})).status_code == 401


async def test_event_create_list_get_search(client):
    org = make_user("ORGANIZER")
    body = {"event_name": f"Jazz-{uuid.uuid4().hex[:6]}", "description": "live", "venue": "Blue Hall", "event_date": FUTURE, "capacity": 50}
    r = await client.post("/api/events", json=body, headers=org["headers"])
    assert r.status_code == 201
    ev = r.json()
    assert ev["available_seats"] == ev["capacity"] == 50 and ev["availability_percent"] == 100.0
    got = await client.get(f"/api/events/{ev['id']}", headers=org["headers"])
    assert got.json()["id"] == ev["id"]
    found = (await client.get("/api/events", params={"search": body["event_name"]}, headers=org["headers"])).json()
    assert [e["id"] for e in found] == [ev["id"]]
    mine = (await client.get("/api/events", params={"mine": True}, headers=org["headers"])).json()
    assert ev["id"] in [e["id"] for e in mine]
    assert (await client.get(f"/api/events/{uuid.uuid4()}", headers=org["headers"])).status_code == 404
    assert (await client.get("/api/events/not-a-uuid", headers=org["headers"])).status_code == 422


async def test_event_validation(client):
    org = make_user("ORGANIZER")
    base = {"event_name": "E", "venue": "V", "event_date": FUTURE, "capacity": 5}
    for patch in ({"capacity": 0}, {"capacity": -3}, {"event_name": ""}, {"event_date": "2030-01-01T10:00:00"}):
        r = await client.post("/api/events", json={**base, **patch}, headers=org["headers"])
        assert r.status_code == 422, patch


async def test_capacity_cannot_drop_below_allocated(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 10)
    u = make_user()
    await client.post("/api/holds", json={"event_id": str(eid), "seat_count": 4}, headers=u["headers"])

    r = await client.put(f"/api/events/{eid}", json={"capacity": 3}, headers=org["headers"])
    assert r.status_code == 409 and r.json()["code"] == "CAPACITY_BELOW_ALLOCATED"
    assert db_state(eid)["capacity"] == 10

    r = await client.put(f"/api/events/{eid}", json={"capacity": 4}, headers=org["headers"])
    assert r.status_code == 200
    s = db_state(eid)
    assert (s["capacity"], s["available_seats"]) == (4, 0)

    r = await client.put(f"/api/events/{eid}", json={"capacity": 12, "venue": "New Hall"}, headers=org["headers"])
    assert r.status_code == 200 and r.json()["venue"] == "New Hall"
    s = db_state(eid)
    assert (s["capacity"], s["available_seats"]) == (12, 8)


async def test_hold_lifecycle_and_my_bookings_sections(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 20)
    u = make_user()
    mk = lambda n: client.post("/api/holds", json={"event_id": str(eid), "seat_count": n}, headers=u["headers"])  # noqa: E731
    active = (await mk(1)).json()
    to_cancel = (await mk(2)).json()
    to_confirm = (await mk(3)).json()
    to_cancel_booking = (await mk(4)).json()
    await client.delete(f"/api/holds/{to_cancel['hold_id']}", headers=u["headers"])
    b1 = (await client.post(f"/api/holds/{to_confirm['hold_id']}/confirm", headers={**u["headers"], "Idempotency-Key": "m1"})).json()
    b2 = (await client.post(f"/api/holds/{to_cancel_booking['hold_id']}/confirm", headers={**u["headers"], "Idempotency-Key": "m2"})).json()
    await client.post(f"/api/bookings/{b2['booking_id']}/cancel", headers=u["headers"])

    mine = (await client.get("/api/my-bookings", headers=u["headers"])).json()
    by_hold = {h["hold_id"]: h for h in mine["holds"]}
    assert by_hold[active["hold_id"]]["status"] == "ACTIVE" and by_hold[active["hold_id"]]["remaining_seconds"] > 0
    assert by_hold[to_cancel["hold_id"]]["status"] == "CANCELLED"
    assert by_hold[to_confirm["hold_id"]]["status"] == "CONFIRMED"
    by_book = {b["booking_id"]: b for b in mine["bookings"]}
    assert by_book[b1["booking_id"]]["status"] == "CONFIRMED" and by_book[b1["booking_id"]]["event_name"] == "Test Event"
    assert by_book[b2["booking_id"]]["status"] == "CANCELLED"

    summary = (await client.get("/api/dashboard/summary", headers=u["headers"])).json()
    assert summary["my_active_holds"] == 1 and summary["my_confirmed_bookings"] == 1

    # cancelling a confirmed hold directly is refused, and confirmed hold stays confirmed
    r = await client.delete(f"/api/holds/{to_confirm['hold_id']}", headers=u["headers"])
    assert r.status_code == 409
    s = db_state(eid)
    assert s["available_seats"] == 20 - 1 - 3  # active(1) + confirmed(3); cancelled ones returned


async def test_cannot_hold_past_event_or_unknown_event(client):
    org = make_user("ORGANIZER")
    past = make_event_db(org["id"], 5, days=-1)
    u = make_user()
    r = await client.post("/api/holds", json={"event_id": str(past), "seat_count": 1}, headers=u["headers"])
    assert r.status_code == 409 and r.json()["code"] == "EVENT_CLOSED"
    r = await client.post("/api/holds", json={"event_id": str(uuid.uuid4()), "seat_count": 1}, headers=u["headers"])
    assert r.status_code == 404


async def test_error_responses_are_safe(client):
    u = make_user()
    r = await client.post("/api/holds", content=b"{not json", headers={**u["headers"], "content-type": "application/json"})
    assert r.status_code == 422
    assert "Traceback" not in r.text and "sqlalchemy" not in r.text.lower() and "password" not in r.text.lower()
