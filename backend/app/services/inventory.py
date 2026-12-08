"""Low-level inventory primitives shared by every write path.

Lock order used everywhere:  1) event row  ->  2) hold row(s)  ->  3) booking row.
Every statement here is plain Core SQL so no stale ORM identity-map state can mask a change.
"""
import logging
import uuid

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.database import unit_of_work
from app.models import Booking, Event, Hold

log = logging.getLogger("inventory")


def lock_event(db: Session, event_id: uuid.UUID):
    """Lock 1: take the event row lock. Returns None if the event doesn't exist."""
    return db.execute(
        select(
            Event.id,
            Event.organizer_id,
            Event.status,
            Event.capacity,
            Event.available_seats,
            (Event.event_date > func.now()).label("upcoming"),
        )
        .where(Event.id == event_id)
        .with_for_update()
    ).first()


def release_expired_locked(db: Session, event_id: uuid.UUID) -> int:
    """Expire lapsed ACTIVE holds of one event and give their seats back.

    PRECONDITION: caller already holds the event row lock (lock_event) in this transaction.

    The status transition is conditional (`WHERE status='ACTIVE'`) and RETURNING tells us exactly
    which rows *this* statement moved. Seats are restored only for those rows, so a hold's seats
    can be released at most once no matter how many workers/requests race.
    """
    rows = db.execute(
        update(Hold)
        .where(
            Hold.event_id == event_id,
            Hold.status == "ACTIVE",
            Hold.expires_at <= func.clock_timestamp(),
        )
        .values(status="EXPIRED", updated_at=func.now())
        .returning(Hold.seat_count)
        .execution_options(synchronize_session=False)
    ).all()
    released = sum(r.seat_count for r in rows)
    if released:
        restore_seats(db, event_id, released)
        log.info(
            "expired holds released",
            extra={"event_id": str(event_id), "holds": len(rows), "seats": released},
        )
    return released


def restore_seats(db: Session, event_id: uuid.UUID, seats: int) -> None:
    """Add seats back. CK available_seats <= capacity is the safety net against double release."""
    db.execute(
        update(Event)
        .where(Event.id == event_id)
        .values(available_seats=Event.available_seats + seats, updated_at=func.now())
        .execution_options(synchronize_session=False)
    )


def expire_event(db: Session, event_id: uuid.UUID) -> int:
    """Own transaction: lock event, release its lapsed holds, commit."""
    with unit_of_work(db):
        if lock_event(db, event_id) is None:
            return 0
        return release_expired_locked(db, event_id)


def lapsed_event_ids(db: Session) -> list[uuid.UUID]:
    return list(
        db.execute(
            select(Hold.event_id)
            .where(Hold.status == "ACTIVE", Hold.expires_at <= func.clock_timestamp())
            .distinct()
        ).scalars()
    )


def sweep_expired(db: Session) -> int:
    """Expire lapsed holds across all events, one short transaction per event."""
    ids = lapsed_event_ids(db)
    db.rollback()  # end the read-only transaction before taking write locks
    total = 0
    for event_id in ids:
        total += expire_event(db, event_id)
    return total


def lazy_expire_event(db: Session, event_id: uuid.UUID) -> None:
    """Cheap pre-read: only takes the event lock if something has actually lapsed."""
    has_lapsed = db.execute(
        select(Hold.id)
        .where(
            Hold.event_id == event_id,
            Hold.status == "ACTIVE",
            Hold.expires_at <= func.clock_timestamp(),
        )
        .limit(1)
    ).first()
    db.rollback()
    if has_lapsed:
        expire_event(db, event_id)


def allocation_sums(db: Session, event_id: uuid.UUID) -> tuple[int, int]:
    """(active_held_seats, confirmed_booked_seats) computed from the records, using DB time."""
    held = db.execute(
        select(func.coalesce(func.sum(Hold.seat_count), 0)).where(
            Hold.event_id == event_id, Hold.status == "ACTIVE", Hold.expires_at > func.now()
        )
    ).scalar_one()
    booked = db.execute(
        select(func.coalesce(func.sum(Booking.seat_count), 0)).where(
            Booking.event_id == event_id, Booking.status == "CONFIRMED"
        )
    ).scalar_one()
    return int(held), int(booked)


# The exact atomic statement from the spec, kept as raw SQL on purpose.
ATOMIC_DECREMENT = text(
    """
    UPDATE events
       SET available_seats = available_seats - :seat_count,
           updated_at = now()
     WHERE id = :event_id
       AND available_seats >= :seat_count
    RETURNING id
    """
)
