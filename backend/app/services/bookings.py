import logging
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.database import unit_of_work
from app.models import Booking, Event, Hold
from app.services import inventory
from app.services.holds import CurrentUser, booking_view
from app.utils.errors import AppError, not_found

log = logging.getLogger("bookings")


def get_booking(db: Session, user: CurrentUser, booking_id: uuid.UUID) -> dict:
    owned = db.execute(
        select(Booking.id).where(Booking.id == booking_id, Booking.user_id == user.id)
    ).first()
    if owned is None:
        raise not_found("Booking")
    out = booking_view(db, booking_id)
    db.rollback()
    return out


def cancel_booking(db: Session, user: CurrentUser, booking_id: uuid.UUID) -> dict:
    peek = db.execute(
        select(Booking.event_id, Booking.hold_id).where(
            Booking.id == booking_id, Booking.user_id == user.id
        )
    ).first()
    db.rollback()
    if peek is None:
        raise not_found("Booking")

    with unit_of_work(db):
        inventory.lock_event(db, peek.event_id)  # lock 1
        db.execute(select(Hold.id).where(Hold.id == peek.hold_id).with_for_update())  # lock 2
        cur = db.execute(
            select(Booking.status)
            .where(Booking.id == booking_id, Booking.user_id == user.id)
            .with_for_update()  # lock 3
        ).first()
        if cur is None:
            raise not_found("Booking")
        moved = db.execute(
            update(Booking)
            .where(
                Booking.id == booking_id, Booking.user_id == user.id, Booking.status == "CONFIRMED"
            )
            .values(status="CANCELLED", updated_at=func.now())
            .returning(Booking.seat_count)
            .execution_options(synchronize_session=False)
        ).first()
        if moved is None:
            raise AppError(409, "BOOKING_NOT_CANCELLABLE", f"Booking is already {cur.status.lower()}")
        inventory.restore_seats(db, peek.event_id, moved.seat_count)
        out = booking_view(db, booking_id)
    log.info("booking cancelled", extra={"booking_id": str(booking_id), "seats": moved.seat_count})
    return out


def my_bookings(db: Session, user: CurrentUser) -> dict:
    inventory.sweep_expired(db)  # lapsed holds show as EXPIRED, not ACTIVE
    holds = db.execute(
        select(
            Hold.id.label("hold_id"),
            Hold.event_id,
            Event.event_name,
            Event.status.label("event_status"),
            Event.event_date,
            Event.venue,
            Hold.status,
            Hold.seat_count,
            Hold.expires_at,
            Hold.created_at,
            func.greatest(
                0, func.floor(func.extract("epoch", Hold.expires_at - func.clock_timestamp()))
            ).label("remaining_seconds"),
        )
        .join(Event, Event.id == Hold.event_id)
        .where(Hold.user_id == user.id)
        .order_by(Hold.created_at.desc())
        .limit(500)
    ).all()
    bookings = db.execute(
        select(
            Booking.id.label("booking_id"),
            Booking.hold_id,
            Booking.event_id,
            Event.event_name,
            Event.status.label("event_status"),
            Event.event_date,
            Event.venue,
            Booking.seat_count,
            Booking.status,
            Booking.created_at,
        )
        .join(Event, Event.id == Booking.event_id)
        .where(Booking.user_id == user.id)
        .order_by(Booking.created_at.desc())
        .limit(500)
    ).all()
    db.rollback()
    return {
        "holds": [
            {
                **dict(h._mapping),
                "remaining_seconds": int(h.remaining_seconds) if h.status == "ACTIVE" else 0,
            }
            for h in holds
        ],
        "bookings": [dict(b._mapping) for b in bookings],
    }
