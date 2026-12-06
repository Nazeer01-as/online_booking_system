import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.middleware.auth import require_organizer
from app.schemas import ReconciliationFixOut, ReconciliationRow
from app.services import reconciliation as svc
from app.services.holds import CurrentUser

# Organizers reconcile their OWN events only; there is no global super-admin role in the spec.
router = APIRouter(prefix="/api/admin", tags=["admin"])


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
