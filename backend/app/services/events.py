import logging
import uuid

from sqlalchemy import and_, func, select, update
from sqlalchemy.orm import Session

from app.database import unit_of_work
from app.models import Booking, Event, Hold, User
from app.schemas import EventCreate, EventUpdate
from app.services import inventory
from app.services.holds import CurrentUser
from app.utils.errors import AppError, not_found

log = logging.getLogger("events")


def _held_sq():
    return (
        select(Hold.event_id.label("event_id"), func.sum(Hold.seat_count).label("held"))
        .where(Hold.status == "ACTIVE", Hold.expires_at > func.now())
        .group_by(Hold.event_id)
        .subquery()
    )


def _booked_sq():
    return (
        select(Booking.event_id.label("event_id"), func.sum(Booking.seat_count).label("booked"))
        .where(Booking.status == "CONFIRMED")
        .group_by(Booking.event_id)
        .subquery()
    )


def _event_select():
    h, b = _held_sq(), _booked_sq()
    stmt = (
        select(
            Event.id,
            Event.organizer_id,
            Event.event_name,
            Event.description,
            Event.venue,
            Event.event_date,
            Event.capacity,
            Event.available_seats,
            Event.status,
            func.coalesce(h.c.held, 0).label("active_held_seats"),
            func.coalesce(b.c.booked, 0).label("confirmed_booked_seats"),
            Event.created_at,
            Event.updated_at,
        )
        .select_from(Event)
        .outerjoin(h, h.c.event_id == Event.id)
        .outerjoin(b, b.c.event_id == Event.id)
    )
    return stmt


def _event_dict(row) -> dict:
    d = dict(row._mapping)
    d["availability_percent"] = round(100.0 * d["available_seats"] / d["capacity"], 1)
    d["active_held_seats"] = int(d["active_held_seats"])
    d["confirmed_booked_seats"] = int(d["confirmed_booked_seats"])
    return d


def create_event(db: Session, user: CurrentUser, data: EventCreate) -> dict:
    with unit_of_work(db):
        new_id = db.execute(
            Event.__table__.insert()
            .values(
                organizer_id=user.id,
                event_name=data.event_name.strip(),
                description=data.description,
                venue=data.venue.strip(),
                event_date=data.event_date,
                capacity=data.capacity,
                available_seats=data.capacity,  # available = capacity at creation
            )
            .returning(Event.id)
        ).scalar_one()
    return get_event(db, new_id)


def get_event(db: Session, event_id: uuid.UUID) -> dict:
    inventory.lazy_expire_event(db, event_id)
    row = db.execute(_event_select().where(Event.id == event_id)).first()
    db.rollback()
    if row is None:
        raise not_found("Event")
    return _event_dict(row)


def _ilike_pattern(q: str) -> str:
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def list_events(
    db: Session,
    *,
    search: str | None,
    available_only: bool,
    upcoming_only: bool,
    organizer_id: uuid.UUID | None,
    limit: int,
    offset: int,
) -> list[dict]:
    inventory.sweep_expired(db)
    stmt = _event_select()
    conds = []
    if search and (q := search.strip()):
        like = _ilike_pattern(q)
        conds.append(
            Event.event_name.ilike(like, escape="\\")
            | Event.venue.ilike(like, escape="\\")
            | Event.description.ilike(like, escape="\\")
        )
    if available_only:
        conds.append(Event.status == "ACTIVE")
        conds.append(Event.available_seats > 0)
    if upcoming_only:
        conds.append(Event.event_date > func.now())
    if organizer_id:
        conds.append(Event.organizer_id == organizer_id)
    if conds:
        stmt = stmt.where(and_(*conds))
    rows = db.execute(stmt.order_by(Event.event_date.asc(), Event.id).limit(limit).offset(offset)).all()
    db.rollback()
    return [_event_dict(r) for r in rows]


def availability(db: Session, event_id: uuid.UUID) -> dict:
    inventory.lazy_expire_event(db, event_id)
    ev = db.execute(
        select(Event.id, Event.capacity, Event.available_seats).where(Event.id == event_id)
    ).first()
    if ev is None:
        db.rollback()
        raise not_found("Event")
    held, booked = inventory.allocation_sums(db, event_id)
    db.rollback()
    return {
        "event_id": ev.id,
        "capacity": ev.capacity,
        "available_seats": ev.available_seats,
        "active_held_seats": held,
        "confirmed_booked_seats": booked,
        "total_allocated": held + booked,
    }


def update_event(db: Session, user: CurrentUser, event_id: uuid.UUID, data: EventUpdate) -> dict:
    changes = data.model_dump(exclude_unset=True)
    with unit_of_work(db):
        ev = inventory.lock_event(db, event_id)
        if ev is None or ev.organizer_id != user.id:
            raise not_found("Event")  # don't reveal other organizers' events
        if ev.status == "CANCELLED":
            raise AppError(409, "EVENT_CANCELLED", "Cancelled events cannot be edited")
        inventory.release_expired_locked(db, event_id)
        current = db.execute(
            select(Event.capacity, Event.available_seats).where(Event.id == event_id)
        ).one()
        values: dict = {}
        for field in ("event_name", "description", "venue", "event_date"):
            if field in changes and changes[field] is not None:
                values[field] = changes[field]
        new_cap = changes.get("capacity")
        if new_cap is not None:
            allocated = current.capacity - current.available_seats  # held + confirmed
            if new_cap < allocated:
                raise AppError(
                    409,
                    "CAPACITY_BELOW_ALLOCATED",
                    f"Capacity cannot be below the {allocated} seats already allocated",
                )
            values["capacity"] = new_cap
            values["available_seats"] = new_cap - allocated
        if values:
            db.execute(
                update(Event)
                .where(Event.id == event_id)
                .values(**values, updated_at=func.now())
                .execution_options(synchronize_session=False)
            )
    return get_event(db, event_id)


def cancel_event(db: Session, user: CurrentUser, event_id: uuid.UUID) -> dict:
    """Cancel an event, release all active holds, and keep confirmed bookings intact."""
    with unit_of_work(db):
        ev = inventory.lock_event(db, event_id)
        if ev is None or ev.organizer_id != user.id:
            raise not_found("Event")
        if ev.status == "CANCELLED":
            raise AppError(409, "EVENT_ALREADY_CANCELLED", "Event is already cancelled")
        inventory.release_expired_locked(db, event_id)
        cancelled_holds = db.execute(
            update(Hold)
            .where(Hold.event_id == event_id, Hold.status == "ACTIVE")
            .values(status="CANCELLED", updated_at=func.now())
            .returning(Hold.seat_count)
            .execution_options(synchronize_session=False)
        ).all()
        released = sum(r.seat_count for r in cancelled_holds)
        if released:
            inventory.restore_seats(db, event_id, released)
        db.execute(
            update(Event)
            .where(Event.id == event_id)
            .values(status="CANCELLED", updated_at=func.now())
            .execution_options(synchronize_session=False)
        )
    log.info(
        "event cancelled",
        extra={
            "event_id": str(event_id),
            "released_holds": len(cancelled_holds),
            "released_seats": released,
        },
    )
    return get_event(db, event_id)


def event_bookings(
    db: Session,
    user: CurrentUser,
    event_id: uuid.UUID,
    *,
    limit: int = 200,
    offset: int = 0,
) -> list[dict]:
    """List bookings/attendees for an event owned by the current organizer."""
    ev = db.execute(select(Event.organizer_id).where(Event.id == event_id)).first()
    if ev is None or ev.organizer_id != user.id:
        db.rollback()
        raise not_found("Event")
    rows = db.execute(
        select(
            Booking.id.label("booking_id"),
            Booking.booking_number,
            Booking.user_id,
            User.name.label("attendee_name"),
            User.email.label("attendee_email"),
            Booking.seat_count,
            Booking.status,
            Booking.created_at,
        )
        .join(User, User.id == Booking.user_id)
        .where(Booking.event_id == event_id)
        .order_by(Booking.created_at.desc(), Booking.id)
        .limit(limit)
        .offset(offset)
    ).all()
    db.rollback()
    return [dict(r._mapping) for r in rows]


def admin_bookings(
    db: Session,
    user: CurrentUser,
    *,
    search: str | None = None,
    status: str | None = None,
    event_id: uuid.UUID | None = None,
    limit: int = 200,
    offset: int = 0,
) -> list[dict]:
    """List user bookings across all events owned by the current organizer/admin."""
    conds = [Event.organizer_id == user.id]
    if event_id is not None:
        conds.append(Event.id == event_id)
    if status in ("CONFIRMED", "CANCELLED"):
        conds.append(Booking.status == status)
    if search and (q := search.strip()):
        like = _ilike_pattern(q)
        search_cond = (
            User.name.ilike(like, escape="\\")
            | User.email.ilike(like, escape="\\")
            | Event.event_name.ilike(like, escape="\\")
        )
        num_q = q.lstrip("#")
        if num_q.isdigit() and int(num_q) <= 2**63 - 1:
            search_cond = search_cond | (Booking.booking_number == int(num_q))
        conds.append(search_cond)

    rows = db.execute(
        select(
            Booking.id.label("booking_id"),
            Booking.booking_number,
            Booking.user_id,
            User.name.label("attendee_name"),
            User.email.label("attendee_email"),
            Booking.event_id,
            Event.event_name,
            Event.event_date,
            Event.venue,
            Event.status.label("event_status"),
            Booking.seat_count,
            Booking.status,
            Booking.created_at,
        )
        .join(User, User.id == Booking.user_id)
        .join(Event, Event.id == Booking.event_id)
        .where(and_(*conds))
        .order_by(Booking.created_at.desc(), Booking.id)
        .limit(limit)
        .offset(offset)
    ).all()
    db.rollback()
    return [dict(r._mapping) for r in rows]


def dashboard(db: Session, user: CurrentUser) -> dict:
    inventory.sweep_expired(db)
    total = db.execute(select(func.count()).select_from(Event)).scalar_one()
    avail = db.execute(
        select(func.count())
        .select_from(Event)
        .where(Event.status == "ACTIVE", Event.available_seats > 0, Event.event_date > func.now())
    ).scalar_one()
    holds = db.execute(
        select(func.count())
        .select_from(Hold)
        .where(Hold.user_id == user.id, Hold.status == "ACTIVE", Hold.expires_at > func.now())
    ).scalar_one()
    bookings = db.execute(
        select(func.count())
        .select_from(Booking)
        .where(Booking.user_id == user.id, Booking.status == "CONFIRMED")
    ).scalar_one()
    db.rollback()
    return {
        "total_events": total,
        "available_events": avail,
        "my_active_holds": holds,
        "my_confirmed_bookings": bookings,
    }
