import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.middleware.auth import get_current_user, require_organizer
from app.schemas import (
    AvailabilityOut,
    DashboardOut,
    EventBookingOut,
    EventCreate,
    EventOut,
    EventUpdate,
)
from app.services import events as svc
from app.services.holds import CurrentUser

router = APIRouter(prefix="/api", tags=["events"])


@router.post("/events", response_model=EventOut, status_code=201)
def create_event(
    data: EventCreate,
    user: CurrentUser = Depends(require_organizer),
    db: Session = Depends(get_db),
):
    return svc.create_event(db, user, data)


@router.get("/events", response_model=list[EventOut])
def list_events(
    search: str | None = Query(default=None, max_length=100),
    available_only: bool = False,
    upcoming_only: bool = False,
    mine: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return svc.list_events(
        db,
        search=search,
        available_only=available_only,
        upcoming_only=upcoming_only,
        organizer_id=user.id if mine else None,
        limit=limit,
        offset=offset,
    )


@router.get("/events/{event_id}", response_model=EventOut)
def get_event(
    event_id: uuid.UUID,
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return svc.get_event(db, event_id)


@router.get("/events/{event_id}/availability", response_model=AvailabilityOut)
def get_availability(
    event_id: uuid.UUID,
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return svc.availability(db, event_id)


@router.put("/events/{event_id}", response_model=EventOut)
def update_event(
    event_id: uuid.UUID,
    data: EventUpdate,
    user: CurrentUser = Depends(require_organizer),
    db: Session = Depends(get_db),
):
    return svc.update_event(db, user, event_id, data)


@router.post("/events/{event_id}/cancel", response_model=EventOut)
def cancel_event(
    event_id: uuid.UUID,
    user: CurrentUser = Depends(require_organizer),
    db: Session = Depends(get_db),
):
    return svc.cancel_event(db, user, event_id)


@router.get("/events/{event_id}/bookings", response_model=list[EventBookingOut])
def event_bookings(
    event_id: uuid.UUID,
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: CurrentUser = Depends(require_organizer),
    db: Session = Depends(get_db),
):
    return svc.event_bookings(db, user, event_id, limit=limit, offset=offset)


@router.get("/dashboard/summary", response_model=DashboardOut)
def dashboard(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    return svc.dashboard(db, user)
