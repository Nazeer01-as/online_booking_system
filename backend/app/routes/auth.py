from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.middleware.auth import get_current_user
from app.middleware.rate_limit import AUTH_LIMIT, limiter
from app.schemas import LoginIn, RegisterIn, TokenOut, UserOut
from app.services import auth as auth_service
from app.services.holds import CurrentUser

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=TokenOut, status_code=201)
@limiter.limit(AUTH_LIMIT)
def register(request: Request, data: RegisterIn, db: Session = Depends(get_db)):
    return auth_service.register(db, data)


@router.post("/login", response_model=TokenOut)
@limiter.limit(AUTH_LIMIT)
def login(request: Request, data: LoginIn, db: Session = Depends(get_db)):
    return auth_service.login(db, data)


@router.post("/admin/login", response_model=TokenOut)
@limiter.limit(AUTH_LIMIT)
def admin_login(request: Request, data: LoginIn, db: Session = Depends(get_db)):
    return auth_service.login(db, data.model_copy(update={"portal": "ADMIN"}))


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser = Depends(get_current_user)):
    return {"id": user.id, "name": user.name, "email": user.email, "role": user.role}
