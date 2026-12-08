import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )


def _ts() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('USER','ORGANIZER')", name="ck_users_role"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, server_default="USER")
    created_at: Mapped[datetime] = _ts()


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("capacity > 0", name="ck_events_capacity_positive"),
        CheckConstraint("available_seats >= 0", name="ck_events_available_nonneg"),
        CheckConstraint("available_seats <= capacity", name="ck_events_available_le_capacity"),
        CheckConstraint("status IN ('ACTIVE','CANCELLED')", name="ck_events_status"),
        Index("ix_events_event_date", "event_date"),
        Index("ix_events_organizer_id", "organizer_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    organizer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    event_name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    venue: Mapped[str] = mapped_column(String(200), nullable=False)
    event_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    available_seats: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="ACTIVE")
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class Hold(Base):
    __tablename__ = "holds"
    __table_args__ = (
        CheckConstraint("seat_count > 0", name="ck_holds_seat_count_positive"),
        CheckConstraint(
            "status IN ('ACTIVE','CONFIRMED','EXPIRED','CANCELLED')", name="ck_holds_status"
        ),
        Index("ix_holds_status_expires_at", "status", "expires_at"),
        Index("ix_holds_event_status", "event_id", "status"),
        Index("ix_holds_user_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    booking_number: Mapped[int] = mapped_column(
        BigInteger,
        server_default=text("nextval('bookings_booking_number_seq')"),
        unique=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id"), nullable=False)
    seat_count: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="ACTIVE")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = (
        UniqueConstraint("hold_id", name="uq_bookings_hold_id"),
        CheckConstraint("seat_count > 0", name="ck_bookings_seat_count_positive"),
        CheckConstraint("status IN ('CONFIRMED','CANCELLED')", name="ck_bookings_status"),
        Index("ix_bookings_user_id", "user_id"),
        Index("ix_bookings_event_status", "event_id", "status"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    booking_number: Mapped[int] = mapped_column(
        BigInteger,
        server_default=text("nextval('bookings_booking_number_seq')"),
        unique=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id"), nullable=False)
    hold_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("holds.id"), nullable=False)
    seat_count: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="CONFIRMED")
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_idempotency_user_key"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    booking_number: Mapped[int] = mapped_column(
        BigInteger,
        server_default=text("nextval('bookings_booking_number_seq')"),
        unique=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    response_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    booking_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("bookings.id"), nullable=True
    )
    created_at: Mapped[datetime] = _ts()
