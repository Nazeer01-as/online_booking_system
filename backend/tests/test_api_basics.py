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


async def test_separate_user_and_admin_login_portals(client):
    u = make_user("USER")
    org = make_user("ORGANIZER")

    # User login portal allows USER and rejects ORGANIZER
    ok_u = await client.post("/api/auth/login", json={"email": u["email"], "password": "password123", "portal": "USER"})
    assert ok_u.status_code == 200
    bad_org_on_user = await client.post("/api/auth/login", json={"email": org["email"], "password": "password123", "portal": "USER"})
    assert bad_org_on_user.status_code == 403 and bad_org_on_user.json()["code"] == "USER_PORTAL_ONLY"

    # Admin login endpoint allows ORGANIZER and rejects USER
    ok_org = await client.post("/api/auth/admin/login", json={"email": org["email"], "password": "password123"})
    assert ok_org.status_code == 200 and ok_org.json()["user"]["role"] == "ORGANIZER"
    bad_u_on_admin = await client.post("/api/auth/admin/login", json={"email": u["email"], "password": "password123"})
    assert bad_u_on_admin.status_code == 403 and bad_u_on_admin.json()["code"] == "ADMIN_REQUIRED"
    assert (await client.post("/api/auth/admin/login", json={"email": org["email"], "password": "wrong"})).status_code == 401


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
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    base = {"event_name": "E", "venue": "V", "event_date": FUTURE, "capacity": 5}
    for patch in (
        {"capacity": 0},
        {"capacity": -3},
        {"event_name": ""},
        {"event_name": "   "},
        {"venue": "   "},
        {"event_date": "2030-01-01T10:00:00"},
        {"event_date": past},
    ):
        r = await client.post("/api/events", json={**base, **patch}, headers=org["headers"])
        assert r.status_code == 422, patch

    created = (
        await client.post(
            "/api/events",
            json={"event_name": "  Trim Me  ", "venue": "  Hall A  ", "event_date": FUTURE, "capacity": 10},
            headers=org["headers"],
        )
    )
    assert created.status_code == 201
    eid = created.json()["id"]
    assert created.json()["event_name"] == "Trim Me"
    assert created.json()["venue"] == "Hall A"

    for bad_update in (
        {"event_name": "   "},
        {"venue": "   "},
        {"event_name": None},
        {"venue": None},
        {"event_date": None},
        {"capacity": None},
        {"description": None},
        {"event_date": past},
    ):
        r = await client.put(f"/api/events/{eid}", json=bad_update, headers=org["headers"])
        assert r.status_code == 422, bad_update

    ok = await client.put(f"/api/events/{eid}", json={"event_name": "  Renamed  ", "venue": "  Hall B  "}, headers=org["headers"])
    assert ok.status_code == 200
    assert ok.json()["event_name"] == "Renamed"
    assert ok.json()["venue"] == "Hall B"


async def test_search_escapes_sql_wildcards(client):
    org = make_user("ORGANIZER")
    tag = uuid.uuid4().hex[:6]
    await client.post(
        "/api/events",
        json={"event_name": f"Promo 100% {tag}", "venue": "Main", "event_date": FUTURE, "capacity": 10},
        headers=org["headers"],
    )
    await client.post(
        "/api/events",
        json={"event_name": f"Under_score {tag}", "venue": "Main", "event_date": FUTURE, "capacity": 10},
        headers=org["headers"],
    )
    await client.post(
        "/api/events",
        json={"event_name": f"Plain Show {tag}", "venue": "Main", "event_date": FUTURE, "capacity": 10},
        headers=org["headers"],
    )

    pct = (await client.get("/api/events", params={"search": "%"}, headers=org["headers"])).json()
    pct_names = [e["event_name"] for e in pct if tag in e["event_name"]]
    assert pct_names == [f"Promo 100% {tag}"]

    under = (await client.get("/api/events", params={"search": "_"}, headers=org["headers"])).json()
    under_names = [e["event_name"] for e in under if tag in e["event_name"]]
    assert under_names == [f"Under_score {tag}"]


async def test_client_config_endpoint(client):
    r = await client.get("/api/config")
    assert r.status_code == 200
    cfg = r.json()
    assert cfg["max_seats_per_hold"] == 10
    assert cfg["hold_ttl_seconds"] >= 1
    assert isinstance(cfg["allow_organizer_signup"], bool)


async def test_event_cancel_and_attendees(client):
    org = make_user("ORGANIZER")
    other_org = make_user("ORGANIZER")
    ev = (
        await client.post(
            "/api/events",
            json={"event_name": "Cancel Test", "venue": "Arena", "event_date": FUTURE, "capacity": 10},
            headers=org["headers"],
        )
    ).json()
    eid = ev["id"]

    u1 = make_user(name="Attendee One")
    u2 = make_user(name="Attendee Two")

    # u1 confirms a booking for 3 seats
    h1 = (await client.post("/api/holds", json={"event_id": eid, "seat_count": 3}, headers=u1["headers"])).json()
    b1 = (
        await client.post(f"/api/holds/{h1['hold_id']}/confirm", headers={**u1["headers"], "Idempotency-Key": "ev-c1"})
    ).json()
    # u2 holds 4 seats (still ACTIVE)
    h2 = (await client.post("/api/holds", json={"event_id": eid, "seat_count": 4}, headers=u2["headers"])).json()

    # Attendee list: owner sees u1's confirmed booking with numeric booking_number; regular user gets 403; other organizer gets 404
    att = await client.get(f"/api/events/{eid}/bookings", headers=org["headers"])
    assert att.status_code == 200
    assert len(att.json()) == 1
    assert isinstance(att.json()[0]["booking_number"], int) and att.json()[0]["booking_number"] >= 1001
    assert att.json()[0]["booking_number"] == b1["booking_number"]
    assert att.json()[0]["attendee_name"] == "Attendee One"
    assert att.json()[0]["seat_count"] == 3
    assert att.json()[0]["status"] == "CONFIRMED"
    assert (await client.get(f"/api/events/{eid}/bookings", headers=u1["headers"])).status_code == 403
    assert (await client.get(f"/api/events/{eid}/bookings", headers=other_org["headers"])).status_code == 404

    # Admin bookings endpoint lists user bookings across owner's events and supports numeric search
    all_b = await client.get(
        "/api/admin/bookings",
        params={"search": str(b1["booking_number"]), "status": "CONFIRMED"},
        headers=org["headers"],
    )
    assert all_b.status_code == 200
    assert len(all_b.json()) == 1
    assert all_b.json()[0]["booking_number"] == b1["booking_number"]
    assert all_b.json()[0]["event_name"] == "Cancel Test"
    assert (await client.get("/api/admin/bookings", headers=other_org["headers"])).json() == []
    assert (await client.get("/api/admin/bookings", headers=u1["headers"])).status_code == 403

    # Other org cannot cancel; user cannot cancel
    assert (await client.post(f"/api/events/{eid}/cancel", headers=u1["headers"])).status_code == 403
    assert (await client.post(f"/api/events/{eid}/cancel", headers=other_org["headers"])).status_code == 404

    # Owning organizer cancels event -> active holds released, confirmed booking untouched
    cancelled = await client.post(f"/api/events/{eid}/cancel", headers=org["headers"])
    assert cancelled.status_code == 200
    body = cancelled.json()
    assert body["status"] == "CANCELLED"
    assert body["active_held_seats"] == 0
    assert body["confirmed_booked_seats"] == 3
    assert body["available_seats"] == 7

    # u2's hold was cancelled and cannot be confirmed
    h2_now = (await client.get(f"/api/holds/{h2['hold_id']}", headers=u2["headers"])).json()
    assert h2_now["status"] == "CANCELLED"
    assert (
        await client.post(f"/api/holds/{h2['hold_id']}/confirm", headers={**u2["headers"], "Idempotency-Key": "ev-c2"})
    ).status_code == 409

    # New holds, edits, and duplicate cancels are blocked
    r_hold = await client.post("/api/holds", json={"event_id": eid, "seat_count": 1}, headers=u2["headers"])
    assert r_hold.status_code == 409 and r_hold.json()["code"] == "EVENT_CANCELLED"
    assert (await client.put(f"/api/events/{eid}", json={"venue": "New"}, headers=org["headers"])).status_code == 409
    assert (await client.post(f"/api/events/{eid}/cancel", headers=org["headers"])).status_code == 409

    # Excluded from available_only listings
    avail_list = (await client.get("/api/events", params={"available_only": True}, headers=u1["headers"])).json()
    assert eid not in [e["id"] for e in avail_list]

    # Confirmed booking remains confirmed until user cancels it (by numeric booking_number too), and exposes event_status='CANCELLED'
    mine = (await client.get("/api/my-bookings", headers=u1["headers"])).json()
    matched = [b for b in mine["bookings"] if b["booking_id"] == b1["booking_id"]]
    assert len(matched) == 1
    assert matched[0]["booking_number"] == b1["booking_number"]
    assert matched[0]["status"] == "CONFIRMED"
    assert matched[0]["event_status"] == "CANCELLED"
    assert matched[0]["venue"] == "Arena"
    by_num = await client.get(f"/api/bookings/{b1['booking_number']}", headers=u1["headers"])
    assert by_num.status_code == 200 and by_num.json()["booking_id"] == b1["booking_id"]
    assert (await client.post(f"/api/bookings/{b1['booking_number']}/cancel", headers=u1["headers"])).status_code == 200
    assert db_state(uuid.UUID(eid))["available_seats"] == 10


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
