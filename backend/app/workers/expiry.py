"""Background expiry worker.

Stateless by design: every tick re-derives its work from `holds.status/expires_at` in PostgreSQL,
so an application restart loses nothing - the first tick after boot simply finds and releases
whatever lapsed while the process was down. Several instances may run concurrently; each release
is a conditional ACTIVE->EXPIRED transition so seats are returned exactly once.
"""
import logging

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import sessionmaker

from app.database import SessionLocal
from app.services import inventory

log = logging.getLogger("expiry_worker")


def run_expiry_cycle(session_factory: sessionmaker = SessionLocal) -> int:
    """Run one sweep. Returns the number of seats released."""
    with session_factory() as db:
        try:
            released = inventory.sweep_expired(db)
        except Exception:
            db.rollback()
            log.exception("expiry cycle failed")
            return 0
    if released:
        log.info("expiry cycle done", extra={"seats_released": released})
    return released


def start_scheduler(interval_seconds: int, session_factory: sessionmaker = SessionLocal):
    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(
        run_expiry_cycle,
        "interval",
        seconds=interval_seconds,
        kwargs={"session_factory": session_factory},
        id="expire_holds",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )
    scheduler.start()
    # Recovery after a restart: sweep immediately instead of waiting for the first interval.
    run_expiry_cycle(session_factory)
    return scheduler
