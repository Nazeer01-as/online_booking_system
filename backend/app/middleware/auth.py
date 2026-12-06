from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from app.database import SessionLocal
from app.models import User
from app.services.holds import CurrentUser
from app.utils.errors import AppError
from app.utils.security import decode_access_token

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> CurrentUser:
    """Identity comes ONLY from the verified JWT; role is re-read from the DB each request."""
    if creds is None:
        raise AppError(401, "UNAUTHORIZED", "Authentication required")
    user_id = decode_access_token(creds.credentials)
    if user_id is None:
        raise AppError(401, "UNAUTHORIZED", "Invalid or expired token")
    # Short-lived dedicated session so no transaction leaks into the endpoint's own session.
    with SessionLocal() as s:
        row = s.execute(
            select(User.id, User.name, User.email, User.role).where(User.id == user_id)
        ).first()
    if row is None:
        raise AppError(401, "UNAUTHORIZED", "Invalid or expired token")
    return CurrentUser(id=row.id, name=row.name, email=row.email, role=row.role)


def require_organizer(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if user.role != "ORGANIZER":
        raise AppError(403, "FORBIDDEN", "Organizer role required")
    return user
