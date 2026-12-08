import hashlib
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import unit_of_work
from app.models import Booking, Event, Hold, IdempotencyRecord
from app.services import inventory
from app.utils.errors import AppError, not_found

log = logging.getLogger("holds")

_HOLD_COLS = (
    Hold.id.label("hold_id"),
    Hold.event_id,
    Hold.status,
    Hold.seat_count,
    Hold.expires_at,
    func.greatest(
        0, func.floor(func.extract("epoch", Hold.expires_at - func.clock_timestamp()))
    ).label("remaining_seconds"),
)


@dataclass(frozen=True)
class CurrentUser:
    id: uuid.UUID
    name: str
    email: str
    role: str


def _hold_dict(row) -> dict:
    remaining = int(row.remaining_seconds) if row.status == "ACTIVE" else 0
    return {
        "hold_id": row.hold_id,
        "event_id": row.event_id,
        "status": row.status,
        "seat_count": row.seat_count,
        "expires_at": row.expires_at,
        "remaining_seconds": remaining,
    }


# --------------------------------------------------------------------------- create
def create_hold(db: Session, user: CurrentUser, event_id: uuid.UUID, seat_count: int) -> dict:
    ttl = get_settings().hold_ttl_seconds
    with unit_of_work(db):
        # Lock 1: event row. Serialises every inventory change for this event.
        ev = inventory.lock_event(db, event_id)
        if ev is None:
            raise not_found("Event")
        if ev.status == "CANCELLED":
            raise AppError(409, "EVENT_CANCELLED", "This event has been cancelled")
        if not ev.upcoming:
            raise AppError(409, "EVENT_CLOSED", "This event has already taken place")

        # Lapsed holds must give their seats back BEFORE we try to allocate.
        inventory.release_expired_locked(db, event_id)

        # Atomic allocation; no read-then-write window.
        got = db.execute(
            inventory.ATOMIC_DECREMENT, {"event_id": event_id, "seat_count": seat_count}
        ).first()
        if got is None:
            raise AppError(409, "INSUFFICIENT_SEATS", "Not enough seats available")

        # Same transaction: if this INSERT fails, the decrement above rolls back with it.
        row = db.execute(
            text(
                """
                INSERT INTO holds (user_id, event_id, seat_count, status, expires_at)
                VALUES (:user_id, :event_id, :seat_count, 'ACTIVE',
                        clock_timestamp() + (CAST(:ttl AS integer) * interval '1 second'))
                RETURNING id AS hold_id, event_id, status, seat_count, expires_at,
                          GREATEST(0, FLOOR(EXTRACT(EPOCH FROM
                              (expires_at - clock_timestamp())))) AS remaining_seconds
                """
            ),
            {"user_id": user.id, "event_id": event_id, "seat_count": seat_count, "ttl": ttl},
        ).one()
    log.info(
        "hold created",
        extra={"hold_id": str(row.hold_id), "event_id": str(event_id), "seats": seat_count},
    )
    return _hold_dict(row)


# --------------------------------------------------------------------------- read
def _owned_hold_event_id(db: Session, user: CurrentUser, hold_id: uuid.UUID):
    """Unlocked peek used only to learn event_id (needed to lock in order). 404 if not owner."""
    row = db.execute(
        select(Hold.event_id).where(Hold.id == hold_id, Hold.user_id == user.id)
    ).first()
    if row is None:
        raise not_found("Hold")
    return row.event_id


def get_hold(db: Session, user: CurrentUser, hold_id: uuid.UUID) -> dict:
    event_id = _owned_hold_event_id(db, user, hold_id)
    inventory.lazy_expire_event(db, event_id)
    row = db.execute(
        select(*_HOLD_COLS).where(Hold.id == hold_id, Hold.user_id == user.id)
    ).first()
    db.rollback()
    if row is None:
        raise not_found("Hold")
    return _hold_dict(row)


# --------------------------------------------------------------------------- cancel
def cancel_hold(db: Session, user: CurrentUser, hold_id: uuid.UUID) -> dict:
    event_id = _owned_hold_event_id(db, user, hold_id)
    db.rollback()
    with unit_of_work(db):
        inventory.lock_event(db, event_id)  # lock 1
        cur = db.execute(
            select(Hold.status).where(Hold.id == hold_id, Hold.user_id == user.id).with_for_update()
        ).first()  # lock 2
        if cur is None:
            raise not_found("Hold")
        # Conditional transition: only an ACTIVE hold can be cancelled, and only once.
        moved = db.execute(
            update(Hold)
            .where(Hold.id == hold_id, Hold.user_id == user.id, Hold.status == "ACTIVE")
            .values(status="CANCELLED", updated_at=func.now())
            .returning(Hold.seat_count)
            .execution_options(synchronize_session=False)
        ).first()
        if moved is None:
            msg = {
                "CONFIRMED": "Hold is already confirmed; cancel the booking instead",
                "EXPIRED": "Hold has already expired",
                "CANCELLED": "Hold is already cancelled",
            }.get(cur.status, "Hold cannot be cancelled")
            raise AppError(409, "HOLD_NOT_CANCELLABLE", msg)
        inventory.restore_seats(db, event_id, moved.seat_count)
        row = db.execute(select(*_HOLD_COLS).where(Hold.id == hold_id)).one()
    log.info("hold cancelled", extra={"hold_id": str(hold_id), "seats": moved.seat_count})
    return _hold_dict(row)


# --------------------------------------------------------------------------- confirm
class _Lapsed(Exception):
    def __init__(self, event_id: uuid.UUID):
        self.event_id = event_id


def _fingerprint(user_id: uuid.UUID, hold_id: uuid.UUID) -> str:
    return hashlib.sha256(f"{user_id}|{hold_id}|confirm".encode()).hexdigest()


def booking_view(db: Session, booking_id: uuid.UUID) -> dict:
    row = db.execute(
        select(
            Booking.id.label("booking_id"),
            Booking.booking_number,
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
        .where(Booking.id == booking_id)
    ).one()
    return dict(row._mapping)


def confirm_hold(
    db: Session, user: CurrentUser, hold_id: uuid.UUID, idempotency_key: str
) -> tuple[dict, bool]:
    """Returns (booking, replayed). Raises AppError on any rejection."""
    key = (idempotency_key or "").strip()
    if not key or len(key) > 255:
        raise AppError(400, "BAD_IDEMPOTENCY_KEY", "Idempotency-Key header is required (max 255 chars)")
    fp = _fingerprint(user.id, hold_id)

    try:
        with unit_of_work(db):
            # Step 1: claim the key. The unique (user_id, key) index makes exactly one caller win;
            # a concurrent duplicate BLOCKS here until the winner commits or rolls back.
            claimed = db.execute(
                pg_insert(IdempotencyRecord)
                .values(user_id=user.id, idempotency_key=key, request_fingerprint=fp)
                .on_conflict_do_nothing(index_elements=["user_id", "idempotency_key"])
                .returning(IdempotencyRecord.id)
            ).first()

            if claimed is None:
                # Someone already committed this key: resolve it, never create anything.
                rec = db.execute(
                    select(
                        IdempotencyRecord.request_fingerprint, IdempotencyRecord.booking_id
                    ).where(
                        IdempotencyRecord.user_id == user.id,
                        IdempotencyRecord.idempotency_key == key,
                    )
                ).one()
                if rec.request_fingerprint != fp:
                    raise AppError(
                        409,
                        "IDEMPOTENCY_KEY_REUSED",
                        "This Idempotency-Key was already used for a different request",
                    )
                if rec.booking_id is None:
                    raise AppError(409, "REQUEST_IN_PROGRESS", "A request with this key is in progress")
                return booking_view(db, rec.booking_id), True

            # Step 2: ownership (unlocked peek only to learn the event id for lock ordering).
            event_id = _owned_hold_event_id(db, user, hold_id)

            # Step 3: lock 1 = event, lock 2 = hold.
            inventory.lock_event(db, event_id)
            hold = db.execute(
                select(
                    Hold.status,
                    Hold.seat_count,
                    (Hold.expires_at <= func.clock_timestamp()).label("lapsed"),
                )
                .where(Hold.id == hold_id, Hold.user_id == user.id)
                .with_for_update()
            ).first()
            if hold is None:
                raise not_found("Hold")

            if hold.status != "ACTIVE":
                msg = {
                    "CONFIRMED": "Hold is already confirmed",
                    "EXPIRED": "Hold has expired",
                    "CANCELLED": "Hold was cancelled",
                }.get(hold.status, "Hold cannot be confirmed")
                raise AppError(409, f"HOLD_{hold.status}", msg)
            if hold.lapsed:
                raise _Lapsed(event_id)  # rolled back, then swept below

            # Step 4: flip hold ACTIVE -> CONFIRMED (conditional) and create exactly one booking.
            # Inventory is NOT touched: the hold already reserved these seats.
            flipped = db.execute(
                update(Hold)
                .where(Hold.id == hold_id, Hold.status == "ACTIVE")
                .values(status="CONFIRMED", updated_at=func.now())
                .returning(Hold.id)
                .execution_options(synchronize_session=False)
            ).first()
            if flipped is None:
                raise AppError(409, "HOLD_NOT_ACTIVE", "Hold is no longer active")

            booking_id = db.execute(
                pg_insert(Booking)  # lock 3 (new row)
                .values(
                    user_id=user.id,
                    event_id=event_id,
                    hold_id=hold_id,
                    seat_count=hold.seat_count,
                    status="CONFIRMED",
                    idempotency_key=key,
                )
                .returning(Booking.id)
            ).scalar_one()

            db.execute(
                update(IdempotencyRecord)
                .where(IdempotencyRecord.id == claimed.id)
                .values(booking_id=booking_id, response_status=201)
                .execution_options(synchronize_session=False)
            )
            result = booking_view(db, booking_id)
        log.info("hold confirmed", extra={"hold_id": str(hold_id), "booking_id": str(booking_id)})
        return result, False
    except _Lapsed as lapsed:
        # The failed attempt (including its idempotency claim) is rolled back, so the key is not
        # burned. Now persist the expiry so the seats return to inventory.
        inventory.expire_event(db, lapsed.event_id)
        raise AppError(409, "HOLD_EXPIRED", "Hold has expired") from None
    except IntegrityError:
        # e.g. unique(hold_id) tripped by a different key racing for the same hold.
        raise AppError(409, "HOLD_ALREADY_BOOKED", "This hold has already been booked") from None
