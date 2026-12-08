import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.middleware.auth import require_organizer
from app.schemas import AdminBookingOut, ReconciliationFixOut, ReconciliationRow
from app.services import events as event_svc
from app.services import reconciliation as svc
from app.services.holds import CurrentUser

# Organizers reconcile their OWN events only; there is no global super-admin role in the spec.
router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/bookings", response_model=list[AdminBookingOut])
def list_admin_bookings(
    search: str | None = Query(default=None, max_length=100),
    status: Literal["CONFIRMED", "CANCELLED"] | None = None,
    event_id: uuid.UUID | None = None,
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: CurrentUser = Depends(require_organizer),
    db: Session = Depends(get_db),
):
    return event_svc.admin_bookings(
        db, user, search=search, status=status, event_id=event_id, limit=limit, offset=offset
    )


@router.get("/reconciliation", response_model=list[ReconciliationRow])
def reconciliation_report(
    user: CurrentUser = Depends(require_organizer), db: Session = Depends(get_db)
):
    return svc.report(db, user)


@router.post("/reconciliation/{event_id}", response_model=ReconciliationFixOut)
def reconcile_event(
    event_id: uuid.UUID,
    user: CurrentUser = Depends(require_organizer),
    db: Session = Depends(get_db),
):
    return svc.repair_event(db, user, event_id)
