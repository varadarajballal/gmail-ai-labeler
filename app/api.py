"""Week 8: HTTP API (FastAPI).

Start it with:  python run_api.py        Interactive docs: http://127.0.0.1:8000/docs

  GET  /health   public, minimal: is the service alive?         (no data, so hosts can ping it)
  GET  /stats    X-API-Key: counts by status/category, retry queue, last activity
  GET  /logs     X-API-Key: recent processed emails (sender, subject, label, confidence)
  POST /sync     X-API-Key: run one labelling pass right now (?dry_run=true to only preview)

Every endpoint is rate limited (see ratelimit.py): too many requests -> 429 with Retry-After.

The background polling runs inside this same process (BackgroundScheduler), so ONE process does
everything. Run exactly one copy: two copies would poll Gmail twice.
"""
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import func, select, text

from .config import settings
from .db import SessionLocal, init_db
from .gmail_client import AuthRequired
from .logging_setup import setup_logging
from .models import EmailLog, RetryItem
from . import ratelimit, token_store
from .pipeline import run_once
from .scheduler import create_scheduler
from .security import MIN_KEY_LENGTH, require_api_key

log = logging.getLogger("labeler.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    init_db()
    token_store.restore_from_env()
    if len(settings.api_key) < MIN_KEY_LENGTH:
        log.warning("API_KEY is missing or too short: every protected endpoint will answer 503. "
                    "Create one with: python generate_keys.py")
    if not settings.token_encryption_key:
        log.warning("TOKEN_ENCRYPTION_KEY is not set: the Gmail token is stored unencrypted.")
    scheduler = None
    if settings.run_scheduler:
        scheduler = create_scheduler(blocking=False)
        scheduler.start()
        log.info("Background polling started (every %d minute(s))", settings.poll_interval_minutes)
    app.state.scheduler = scheduler
    yield
    if scheduler is not None:
        scheduler.shutdown(wait=False)
        log.info("Background polling stopped")


app = FastAPI(title="Gmail AI Auto-Labeler", version="0.8", lifespan=lifespan)
protected = APIRouter(dependencies=[Depends(ratelimit.general.dependency()), Depends(require_api_key)])


def _iso(dt):
    """SQLite returns times without a timezone; ours are always UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


class LogEntry(BaseModel):
    id: int
    message_id: str
    processed_at: str | None
    sender: str
    subject: str
    category: str | None
    confidence: float | None
    status: str
    action_taken: str
    source: str
    error: str | None


@app.get("/health", dependencies=[Depends(ratelimit.public.dependency())])
def health():
    """Public and deliberately minimal: no counts, no email data."""
    scheduler = getattr(app.state, "scheduler", None)
    body = {"status": "ok", "time": datetime.now(timezone.utc).isoformat(),
            "scheduler": "disabled" if scheduler is None
            else ("running" if scheduler.running else "stopped")}
    try:
        with SessionLocal() as session:
            session.execute(text("SELECT 1"))
        body["database"] = "ok"
    except Exception:
        log.exception("health check: database not reachable")
        body["status"], body["database"] = "degraded", "error"
        return JSONResponse(body, status_code=503)
    return body


@protected.get("/stats")
def stats():
    with SessionLocal() as session:
        by_status = dict(session.execute(select(EmailLog.status, func.count()).group_by(EmailLog.status)).all())
        by_category = dict(session.execute(
            select(func.coalesce(EmailLog.category, "-"), func.count())
            .group_by(EmailLog.category).order_by(func.count().desc())).all())
        retry = dict(session.execute(select(RetryItem.status, func.count()).group_by(RetryItem.status)).all())
        last = session.scalar(select(func.max(EmailLog.processed_at)))
    return {
        "total_emails": sum(by_status.values()),
        "by_status": by_status,
        "by_category": by_category,
        "retry_queue": retry,
        "last_processed_at": _iso(last),
        "settings": {
            "confidence_threshold": settings.confidence_threshold,
            "enable_star": settings.enable_star,
            "enable_archive": settings.enable_archive,
            "poll_interval_minutes": settings.poll_interval_minutes,
        },
    }


@protected.get("/logs", response_model=list[LogEntry])
def logs(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
         status: str | None = None, category: str | None = None):
    query = select(EmailLog).order_by(EmailLog.processed_at.desc(), EmailLog.id.desc())
    if status:
        query = query.where(EmailLog.status == status)
    if category:
        query = query.where(EmailLog.category == category)
    with SessionLocal() as session:
        rows = session.scalars(query.limit(limit).offset(offset)).all()
    return [LogEntry(id=r.id, message_id=r.message_id, processed_at=_iso(r.processed_at),
                     sender=r.sender, subject=r.subject, category=r.category,
                     confidence=r.confidence, status=r.status, action_taken=r.action_taken,
                     source=r.source, error=r.error) for r in rows]


@protected.post("/sync", dependencies=[Depends(ratelimit.sync.dependency())])
def sync(dry_run: bool = False):
    """Run one labelling pass now. A plain `def`, so FastAPI runs it in a worker thread and the
    API stays responsive while the AI calls (a couple of seconds per email) are in progress."""
    try:
        counts = run_once(dry_run=dry_run, interactive=False)
    except AuthRequired as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception:
        # e.g. Google or the AI service cannot be reached: report it plainly, keep details in the log
        log.exception("/sync failed")
        raise HTTPException(status_code=502, detail="The run failed (a service may be unreachable). See the log.")
    if counts["busy"]:
        raise HTTPException(status_code=409, detail="Another run is already in progress")
    return {"dry_run": dry_run, "counts": counts}


app.include_router(protected)
