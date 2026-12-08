import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import unit_of_work
from app.models import User
from app.schemas import LoginIn, RegisterIn
from app.utils.errors import AppError
from app.utils.security import create_access_token, hash_password, verify_password

log = logging.getLogger("auth")


def _user_out(u) -> dict:
    return {"id": u.id, "name": u.name, "email": u.email, "role": u.role}


def register(db: Session, data: RegisterIn) -> dict:
    if data.role == "ORGANIZER" and not get_settings().allow_organizer_signup:
        raise AppError(403, "ORGANIZER_SIGNUP_DISABLED", "Organizer sign-up is disabled")
    email = data.email.lower()
    pw_hash = hash_password(data.password)
    try:
        with unit_of_work(db):
            user = db.execute(
                User.__table__.insert()
                .values(name=data.name, email=email, password_hash=pw_hash, role=data.role)
                .returning(User.id, User.name, User.email, User.role)
            ).one()
    except IntegrityError:
        raise AppError(409, "EMAIL_TAKEN", "An account with this email already exists") from None
    return {
        "access_token": create_access_token(user.id),
        "token_type": "bearer",
        "user": _user_out(user),
    }


def login(db: Session, data: LoginIn) -> dict:
    user = db.execute(
        select(User.id, User.name, User.email, User.role, User.password_hash).where(
            User.email == data.email.lower()
        )
    ).first()
    db.rollback()
    ok = verify_password(data.password, user.password_hash if user else None)
    if not user or not ok:
        raise AppError(401, "INVALID_CREDENTIALS", "Invalid email or password")
    if data.portal == "ADMIN" and user.role != "ORGANIZER":
        raise AppError(
            403,
            "ADMIN_REQUIRED",
            "Admin / Organizer account required. Please sign in on the User Login page.",
        )
    if data.portal == "USER" and user.role != "USER":
        raise AppError(
            403,
            "USER_PORTAL_ONLY",
            "Admin / Organizer accounts must sign in on the Admin Login page.",
        )
    return {
        "access_token": create_access_token(user.id),
        "token_type": "bearer",
        "user": _user_out(user),
    }
