import uuid
from datetime import datetime, timezone
from typing import Literal

from pydantic import AwareDatetime, BaseModel, EmailStr, Field, ValidationInfo, field_validator

from app.config import get_settings

_MAX_SEATS = get_settings().max_seats_per_hold


# ---------- auth ----------
class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    role: Literal["USER", "ORGANIZER"] = "USER"

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    portal: Literal["USER", "ADMIN"] | None = None


class UserOut(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    role: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---------- events ----------
def _strip_required(v: str, field_name: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError(f"{field_name} must not be blank")
    return v


def _require_future(v: datetime) -> datetime:
    if v <= datetime.now(timezone.utc):
        raise ValueError("event_date must be in the future")
    return v


class EventCreate(BaseModel):
    event_name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    venue: str = Field(min_length=1, max_length=200)
    event_date: AwareDatetime
    capacity: int = Field(gt=0, le=1_000_000)

    @field_validator("event_name", "venue")
    @classmethod
    def _strip_text(cls, v: str, info: ValidationInfo) -> str:
        return _strip_required(v, info.field_name or "value")

    @field_validator("event_date")
    @classmethod
    def _future_date(cls, v: AwareDatetime) -> AwareDatetime:
        return _require_future(v)


class EventUpdate(BaseModel):
    event_name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    venue: str | None = Field(default=None, min_length=1, max_length=200)
    event_date: AwareDatetime | None = None
    capacity: int | None = Field(default=None, gt=0, le=1_000_000)

    @field_validator("event_name", "description", "venue", "event_date", "capacity", mode="before")
    @classmethod
    def _reject_null(cls, v, info: ValidationInfo):
        if v is None:
            raise ValueError(f"{info.field_name} must not be null")
        return v

    @field_validator("event_name", "venue")
    @classmethod
    def _strip_text(cls, v: str | None, info: ValidationInfo) -> str | None:
        return None if v is None else _strip_required(v, info.field_name or "value")

    @field_validator("event_date")
    @classmethod
    def _future_date(cls, v: AwareDatetime | None) -> AwareDatetime | None:
        return None if v is None else _require_future(v)


class EventOut(BaseModel):
    id: uuid.UUID
    organizer_id: uuid.UUID
    event_name: str
    description: str
    venue: str
    event_date: datetime
    capacity: int
    available_seats: int
    active_held_seats: int
    confirmed_booked_seats: int
    availability_percent: float
    status: str
    created_at: datetime
    updated_at: datetime


class EventBookingOut(BaseModel):
    booking_id: uuid.UUID
    booking_number: int
    user_id: uuid.UUID
    attendee_name: str
    attendee_email: str
    seat_count: int
    status: str
    created_at: datetime


class AdminBookingOut(EventBookingOut):
    event_id: uuid.UUID
    event_name: str
    event_date: datetime
    venue: str
    event_status: str


class ConfigOut(BaseModel):
    max_seats_per_hold: int
    hold_ttl_seconds: int
    allow_organizer_signup: bool


class AvailabilityOut(BaseModel):
    event_id: uuid.UUID
    capacity: int
    available_seats: int
    active_held_seats: int
    confirmed_booked_seats: int
    total_allocated: int


# ---------- holds / bookings ----------
class HoldCreate(BaseModel):
    event_id: uuid.UUID
    seat_count: int = Field(ge=1, le=_MAX_SEATS)


class HoldOut(BaseModel):
    hold_id: uuid.UUID
    event_id: uuid.UUID
    status: str
    seat_count: int
    expires_at: datetime
    remaining_seconds: int


class BookingOut(BaseModel):
    booking_id: uuid.UUID
    booking_number: int
    hold_id: uuid.UUID
    event_id: uuid.UUID
    event_name: str
    event_status: str
    event_date: datetime
    venue: str
    seat_count: int
    status: str
    created_at: datetime


class HoldDetail(HoldOut):
    event_name: str
    event_status: str
    event_date: datetime
    venue: str
    created_at: datetime


class MyBookingsOut(BaseModel):
    holds: list[HoldDetail]
    bookings: list[BookingOut]


class DashboardOut(BaseModel):
    total_events: int
    available_events: int
    my_active_holds: int
    my_confirmed_bookings: int


# ---------- reconciliation ----------
class ReconciliationRow(BaseModel):
    event_id: uuid.UUID
    event_name: str
    capacity: int
    counter_available_seats: int
    expected_available_seats: int
    active_held_seats: int
    confirmed_booked_seats: int
    discrepancy: int  # counter - expected; 0 means consistent
    consistent: bool


class ReconciliationFixOut(BaseModel):
    event_id: uuid.UUID
    changed: bool
    before: int
    after: int
    expected_available_seats: int
