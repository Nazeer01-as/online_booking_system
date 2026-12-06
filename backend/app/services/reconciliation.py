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
from app.models import Event
from app.services import inventory
from app.services.holds import CurrentUser
from app.utils.errors import AppError, not_found

log = logging.getLogger("reconciliation")


def _row(db: Session, e) -> dict:
    held, booked = inventory.allocation_sums(db, e.id)
    expected = e.capacity - held - booked
    diff = e.available_seats - expected
    if diff != 0:
        log.error(
            "inventory discrepancy",
            extra={
                "event_id": str(e.id),
                "counter": e.available_seats,
                "expected": expected,
                "active_held": held,
                "confirmed": booked,
                "capacity": e.capacity,
            },
        )
    return {
        "event_id": e.id,
        "event_name": e.event_name,
        "capacity": e.capacity,
        "counter_available_seats": e.available_seats,
        "expected_available_seats": expected,
        "active_held_seats": held,
        "confirmed_booked_seats": booked,
        "discrepancy": diff,
        "consistent": diff == 0,
    }


def report(db: Session, user: CurrentUser) -> list[dict]:
    inventory.sweep_expired(db)
    events = db.execute(
        select(Event.id, Event.event_name, Event.capacity, Event.available_seats)
        .where(Event.organizer_id == user.id)
        .order_by(Event.created_at)
    ).all()
    out = [_row(db, e) for e in events]
    db.rollback()
    return out


def repair_event(db: Session, user: CurrentUser, event_id: uuid.UUID) -> dict:
    with unit_of_work(db):
        ev = inventory.lock_event(db, event_id)
        if ev is None or ev.organizer_id != user.id:
            raise not_found("Event")
        inventory.release_expired_locked(db, event_id)
        cur = db.execute(
            select(Event.id, Event.event_name, Event.capacity, Event.available_seats).where(
                Event.id == event_id
            )
        ).one()
        held, booked = inventory.allocation_sums(db, event_id)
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
