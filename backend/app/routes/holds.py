import uuid

from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.middleware.auth import get_current_user
from app.middleware.rate_limit import BOOKING_LIMIT, limiter
from app.schemas import BookingOut, HoldCreate, HoldOut
from app.services import holds as svc
from app.services.holds import CurrentUser

router = APIRouter(prefix="/api/holds", tags=["holds"])


@router.post("", response_model=HoldOut, status_code=201)
@limiter.limit(BOOKING_LIMIT)
def create_hold(
    request: Request,
    data: HoldCreate,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # user identity comes from the JWT; the body carries no user_id by design.
    return svc.create_hold(db, user, data.event_id, data.seat_count)


@router.get("/{hold_id}", response_model=HoldOut)
def get_hold(
    hold_id: uuid.UUID,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return svc.get_hold(db, user, hold_id)


@router.delete("/{hold_id}", response_model=HoldOut)
@limiter.limit(BOOKING_LIMIT)
def cancel_hold(
    request: Request,
    hold_id: uuid.UUID,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return svc.cancel_hold(db, user, hold_id)


@router.post("/{hold_id}/confirm", response_model=BookingOut)
@limiter.limit(BOOKING_LIMIT)
def confirm_hold(
    request: Request,
    hold_id: uuid.UUID,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    booking, replayed = svc.confirm_hold(db, user, hold_id, idempotency_key or "")
    response.status_code = 200 if replayed else 201
    response.headers["Idempotent-Replay"] = "true" if replayed else "false"
    return booking
