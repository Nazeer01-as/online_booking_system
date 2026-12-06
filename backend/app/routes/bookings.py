import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.middleware.auth import get_current_user
from app.middleware.rate_limit import BOOKING_LIMIT, limiter
from app.schemas import BookingOut, MyBookingsOut
from app.services import bookings as svc
from app.services.holds import CurrentUser

router = APIRouter(prefix="/api", tags=["bookings"])


@router.get("/my-bookings", response_model=MyBookingsOut)
def my_bookings(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    return svc.my_bookings(db, user)


@router.get("/bookings/{booking_id}", response_model=BookingOut)
def get_booking(
    booking_id: uuid.UUID,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return svc.get_booking(db, user, booking_id)


@router.post("/bookings/{booking_id}/cancel", response_model=BookingOut)
@limiter.limit(BOOKING_LIMIT)
def cancel_booking(
    request: Request,
    booking_id: uuid.UUID,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return svc.cancel_booking(db, user, booking_id)
