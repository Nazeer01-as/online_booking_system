"""Inventory reconciliation.

Invariant (the truth is the hold/booking records, the counter is a cache of it):

    available_seats = capacity - active_held_seats - confirmed_booked_seats

* `report` is read-only apart from the normal expiry of lapsed holds (a legitimate state
  transition, not a repair). It LOGS every discrepancy.
* `repair_event` is an explicit admin action. It recomputes from records inside one transaction
  holding the event lock, and refuses to act if the records themselves are over-allocated
  (that would need available_seats < 0, i.e. real overselling that needs a human decision).
"""
import logging
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.database import unit_of_work
from app.models import Booking, Event, Hold
from app.services import inventory
from app.services.holds import CurrentUser
from app.utils.errors import AppError, not_found

log = logging.getLogger("reconciliation")


def _query(where_clause):
    """Single-snapshot allocation query. Counts status='ACTIVE' holds so the maths matches available_seats."""
    held_sq = (
        select(Hold.event_id.label("event_id"), func.sum(Hold.seat_count).label("held"))
        .where(Hold.status == "ACTIVE")
        .group_by(Hold.event_id)
        .subquery()
    )
    booked_sq = (
        select(Booking.event_id.label("event_id"), func.sum(Booking.seat_count).label("booked"))
        .where(Booking.status == "CONFIRMED")
        .group_by(Booking.event_id)
        .subquery()
    )
    return (
        select(
            Event.id,
            Event.event_name,
            Event.capacity,
            Event.available_seats,
            func.coalesce(held_sq.c.held, 0).label("active_held_seats"),
            func.coalesce(booked_sq.c.booked, 0).label("confirmed_booked_seats"),
        )
        .select_from(Event)
        .outerjoin(held_sq, held_sq.c.event_id == Event.id)
        .outerjoin(booked_sq, booked_sq.c.event_id == Event.id)
        .where(where_clause)
    )


def _row(r) -> dict:
    held = int(r.active_held_seats)
    booked = int(r.confirmed_booked_seats)
    expected = r.capacity - held - booked
    diff = r.available_seats - expected
    if diff != 0:
        log.error(
            "inventory discrepancy",
            extra={
                "event_id": str(r.id),
                "counter": r.available_seats,
                "expected": expected,
                "active_held": held,
                "confirmed": booked,
                "capacity": r.capacity,
            },
        )
    return {
        "event_id": r.id,
        "event_name": r.event_name,
        "capacity": r.capacity,
        "counter_available_seats": r.available_seats,
        "expected_available_seats": expected,
        "active_held_seats": held,
        "confirmed_booked_seats": booked,
        "discrepancy": diff,
        "consistent": diff == 0,
    }


def report(db: Session, user: CurrentUser) -> list[dict]:
    inventory.sweep_expired(db)
    rows = db.execute(_query(Event.organizer_id == user.id).order_by(Event.created_at)).all()
    out = [_row(r) for r in rows]
    db.rollback()
    return out


def repair_event(db: Session, user: CurrentUser, event_id: uuid.UUID) -> dict:
    with unit_of_work(db):
        ev = inventory.lock_event(db, event_id)
        if ev is None or ev.organizer_id != user.id:
            raise not_found("Event")
        inventory.release_expired_locked(db, event_id)
        cur = db.execute(_query(Event.id == event_id)).one()
        held = int(cur.active_held_seats)
        booked = int(cur.confirmed_booked_seats)
        expected = cur.capacity - held - booked
        if expected < 0:
            log.critical(
                "over-allocation detected; refusing automatic repair",
                extra={"event_id": str(event_id), "allocated": held + booked, "capacity": cur.capacity},
            )
            raise AppError(
                409,
                "OVER_ALLOCATED",
                "Records allocate more seats than capacity; manual intervention required",
            )
        changed = cur.available_seats != expected
        if changed:
            log.warning(
                "inventory counter repaired",
                extra={"event_id": str(event_id), "before": cur.available_seats, "after": expected},
            )
            db.execute(
                update(Event)
                .where(Event.id == event_id)
                .values(available_seats=expected, updated_at=func.now())
                .execution_options(synchronize_session=False)
            )
    return {
        "event_id": event_id,
        "changed": changed,
        "before": cur.available_seats,
        "after": expected,
        "expected_available_seats": expected,
    }
