import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text

from app.config import get_settings
from app.database import SessionLocal, engine
from app.middleware.rate_limit import limiter
from app.routes import admin, auth, bookings, events, holds
from app.schemas import ConfigOut
from app.utils.errors import AppError
from app.utils.logging import configure_logging
from app.workers.expiry import start_scheduler

configure_logging()
log = logging.getLogger("api")
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler = None
    if settings.enable_scheduler:
        scheduler = start_scheduler(settings.expiry_interval_seconds, SessionLocal)
        log.info("expiry scheduler started", extra={"interval": settings.expiry_interval_seconds})
    yield
    if scheduler:
        scheduler.shutdown(wait=False)
    engine.dispose()


app = FastAPI(title="Event Booking API", version="1.0.0", lifespan=lifespan)
app.state.limiter = limiter


@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(_: Request, __: RateLimitExceeded):
    return JSONResponse(
        status_code=429,
        content={"detail": "Too many requests. Please slow down.", "code": "RATE_LIMITED"},
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_origin_regex=settings.cors_origin_regex,
    allow_credentials=False,  # bearer tokens in headers, no cookies
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    expose_headers=["Idempotent-Replay"],
)


@app.middleware("http")
async def request_log(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    start = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = rid
    response.headers["X-Content-Type-Options"] = "nosniff"
    log.info(
        "request",
        extra={
            "request_id": rid,
            "method": request.method,
            "path": request.url.path,
            "status": response.status_code,
            "ms": round((time.perf_counter() - start) * 1000, 1),
        },
    )
    return response


@app.exception_handler(AppError)
async def app_error_handler(_: Request, exc: AppError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message, "code": exc.code})


@app.exception_handler(RequestValidationError)
async def validation_handler(_: Request, exc: RequestValidationError):
    errors = [
        {"field": ".".join(str(p) for p in e["loc"] if p != "body"), "message": e["msg"]}
        for e in exc.errors()
    ]
    return JSONResponse(
        status_code=422, content={"detail": "Validation error", "code": "VALIDATION_ERROR", "errors": errors}
    )


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    log.exception("unhandled error")  # full detail goes to logs only
    return JSONResponse(
        status_code=500, content={"detail": "Internal server error", "code": "INTERNAL_ERROR"}
    )


@app.get("/health", tags=["meta"])
def health():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/api/config", response_model=ConfigOut, tags=["meta"])
def client_config():
    return {
        "max_seats_per_hold": settings.max_seats_per_hold,
        "hold_ttl_seconds": settings.hold_ttl_seconds,
        "allow_organizer_signup": settings.allow_organizer_signup,
    }


for r in (auth.router, events.router, holds.router, bookings.router, admin.router):
    app.include_router(r)
