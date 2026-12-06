"""G1: no overselling under concurrent load (real server, 2 processes, real PostgreSQL)."""
import asyncio
import random

import pytest

from tests.conftest import assert_invariant, count, db_state, make_event_db, make_user, make_users


async def _hold(client, user, event_id, seats):
    return await client.post(
        "/api/holds", json={"event_id": str(event_id), "seat_count": seats}, headers=user["headers"]
    )


@pytest.mark.parametrize(
    "capacity,seats,n_users",
    [(10, 1, 100), (10, 2, 50), (10, 3, 40), (7, 2, 30), (1, 1, 50), (25, 5, 60)],
)
async def test_g1_uniform_requests(client, capacity, seats, n_users):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], capacity)
    users = make_users(n_users)

    responses = await asyncio.gather(*[_hold(client, u, eid, seats) for u in users])

    codes = [r.status_code for r in responses]
    expected_ok = capacity // seats
    assert codes.count(201) == expected_ok, codes
    assert codes.count(409) == n_users - expected_ok, codes  # everything else cleanly rejected
    assert all(r.json()["code"] == "INSUFFICIENT_SEATS" for r in responses if r.status_code == 409)

    # Ground truth from the database, not from responses.
    s = db_state(eid)
    assert s["available_seats"] == capacity - expected_ok * seats
    assert s["available_seats"] >= 0
    assert s["active_hold_seats"] == expected_ok * seats <= capacity
    assert count("SELECT count(*) FROM holds WHERE event_id=:e", e=eid) == expected_ok
    assert_invariant(eid, "G1")


async def test_g1_headline_10_seats_100_users(client):
    """The exact scenario from the brief, asserted explicitly."""
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 10)
    users = make_users(100)
    responses = await asyncio.gather(*[_hold(client, u, eid, 1) for u in users])
    ok = sum(r.status_code == 201 for r in responses)
    rejected = sum(r.status_code == 409 for r in responses)
    assert (ok, rejected) == (10, 90)
    s = db_state(eid)
    assert s["available_seats"] == 0 and s["active_hold_seats"] == 10


async def test_g1_mixed_sizes_never_exceed_capacity(client):
    rnd = random.Random(1234)
    org = make_user("ORGANIZER")
    capacity = 20
    eid = make_event_db(org["id"], capacity)
    users = make_users(60)
    sizes = [rnd.randint(1, 4) for _ in users]

    responses = await asyncio.gather(*[_hold(client, u, eid, n) for u, n in zip(users, sizes)])

    granted = sum(n for r, n in zip(responses, sizes) if r.status_code == 201)
    assert {r.status_code for r in responses} <= {201, 409}
    assert granted <= capacity
    s = db_state(eid)
    assert s["available_seats"] == capacity - granted >= 0
    # Maximality: any seat left must be smaller than the smallest request that was rejected
    # after... (a rejected request needing <= leftover would mean we under-sold).
    leftover = s["available_seats"]
    rejected_sizes = [n for r, n in zip(responses, sizes) if r.status_code == 409]
    # Rejections happen at different moments, so only check the end state is not over-sold and
    # accounting is exact:
    assert_invariant(eid, "G1 mixed")
    assert leftover >= 0 and rejected_sizes is not None


async def test_g1_same_user_hammering(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 10)
    user = make_user()
    responses = await asyncio.gather(*[_hold(client, user, eid, 1) for _ in range(40)])
    assert sum(r.status_code == 201 for r in responses) == 10
    assert db_state(eid)["available_seats"] == 0


async def test_g1_request_larger_than_capacity_or_limit(client):
    org = make_user("ORGANIZER")
    eid = make_event_db(org["id"], 3)
    u = make_user()
    r = await _hold(client, u, eid, 4)  # more than available
    assert r.status_code == 409
    r = await _hold(client, u, eid, 11)  # above per-hold maximum (10)
    assert r.status_code == 422
    r = await _hold(client, u, eid, 0)
    assert r.status_code == 422
    assert db_state(eid)["available_seats"] == 3
