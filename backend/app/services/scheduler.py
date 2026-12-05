import asyncio
from datetime import datetime, timezone
import logging
import os
import time
from typing import Any, Callable

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.observability import app_logger, log_structured, monitor
from app.core.ws import ws_manager
from app.models.core import ScheduledJobRun, SystemSetting
from app.services.alert_scanner import run_full_alert_scan


def get_scan_interval_seconds(db: Session) -> int:
    row = db.query(SystemSetting).filter(SystemSetting.key == "alert_scan_interval_minutes").first()
    minutes = settings.ALERT_SCAN_INTERVAL_MINUTES
    if row:
        try:
            minutes = int(float(row.value))
        except (TypeError, ValueError):
            minutes = settings.ALERT_SCAN_INTERVAL_MINUTES
    clamped = max(1, min(1440, minutes))
    return clamped * 60


def execute_scheduled_alert_scan(
    session_factory: sessionmaker | Callable[[], Session] = SessionLocal,
    trigger_type: str = "SCHEDULED",
    max_retries: int | None = None,
    scan_fn: Callable[[Session], dict[str, Any]] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
    broadcast: bool = True,
) -> dict[str, Any]:
    """Run full alert scan safely with retry, monitoring hooks, and persisted job audit."""
    retries = settings.ALERT_SCAN_MAX_RETRIES if max_retries is None else max(0, max_retries)
    runner = scan_fn or run_full_alert_scan
    sleeper = sleep_fn or time.sleep
    started_at = datetime.now(timezone.utc)
    t0 = time.perf_counter()
    last_error: Exception | None = None

    for attempt in range(1, retries + 2):
        db = session_factory()
        try:
            result = runner(db)
            finished_at = datetime.now(timezone.utc)
            duration_ms = int((time.perf_counter() - t0) * 1000)
            alerts_generated = int(result.get("alerts_generated", 0))
            run_row = ScheduledJobRun(
                job_name="ALERT_SCAN",
                trigger_type=trigger_type,
                status="SUCCESS",
                attempt_count=attempt,
                alerts_generated=alerts_generated,
                duration_ms=duration_ms,
                summary=result,
                error_message=None,
                started_at=started_at,
                finished_at=finished_at,
            )
            db.add(run_row)
            db.commit()

            log_structured(
                app_logger,
                logging.INFO,
                "Alert scan completed",
                job_name="ALERT_SCAN",
                trigger_type=trigger_type,
                attempt_count=attempt,
                alerts_generated=alerts_generated,
                duration_ms=duration_ms,
            )
            if broadcast and alerts_generated > 0:
                ws_manager.broadcast_sync("ALERTS_SCANNED", {"alerts_generated": alerts_generated, "trigger": trigger_type})
            return {
                "status": "SUCCESS",
                "attempt_count": attempt,
                "duration_ms": duration_ms,
                **result,
            }
        except Exception as exc:
            last_error = exc
            db.rollback()
            monitor.record_failure("SCHEDULER", f"ALERT_SCAN attempt {attempt} failed: {type(exc).__name__}")
            log_structured(
                app_logger,
                logging.ERROR,
                "Alert scan attempt failed",
                job_name="ALERT_SCAN",
                trigger_type=trigger_type,
                attempt=attempt,
                max_attempts=retries + 1,
                error=f"{type(exc).__name__}: {str(exc)[:180]}",
            )
            if attempt <= retries:
                sleeper(min(2.0 * attempt, 5.0))
        finally:
            db.close()

    # All attempts exhausted -> persist failure status in a clean session
    finished_at = datetime.now(timezone.utc)
    duration_ms = int((time.perf_counter() - t0) * 1000)
    err_msg = f"{type(last_error).__name__}: {str(last_error)}"[:300] if last_error else "Unknown scheduler failure"
    err_db = session_factory()
    try:
        err_db.add(
            ScheduledJobRun(
                job_name="ALERT_SCAN",
                trigger_type=trigger_type,
                status="FAILED",
                attempt_count=retries + 1,
                alerts_generated=0,
                duration_ms=duration_ms,
                summary={},
                error_message=err_msg,
                started_at=started_at,
                finished_at=finished_at,
            )
        )
        err_db.commit()
    except Exception as persist_exc:
        err_db.rollback()
        monitor.record_failure("DATABASE", f"Failed to persist ScheduledJobRun: {type(persist_exc).__name__}")
    finally:
        err_db.close()

    return {
        "status": "FAILED",
        "attempt_count": retries + 1,
        "alerts_generated": 0,
        "duration_ms": duration_ms,
        "error": err_msg,
    }


class AlertScheduler:
    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None
        self._stop_event: asyncio.Event | None = None

    def is_enabled(self) -> bool:
        env_override = os.getenv("AUTO_SCHEDULER_ENABLED")
        if env_override is not None:
            return env_override.strip().lower() not in {"0", "false", "no", "off"}
        return bool(settings.AUTO_SCHEDULER_ENABLED)

    async def start(self) -> None:
        if not self.is_enabled() or self._task is not None:
            return
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self._loop(), name="cmrl-alert-scheduler")

    async def stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        assert self._stop_event is not None
        # Brief initial delay so startup stays snappy
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=10.0)
            return
        except asyncio.TimeoutError:
            pass

        while not self._stop_event.is_set():
            await asyncio.to_thread(execute_scheduled_alert_scan, SessionLocal, "SCHEDULED")
            interval_sec = await asyncio.to_thread(self._read_interval_seconds)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=float(interval_sec))
                break
            except asyncio.TimeoutError:
                continue

    @staticmethod
    def _read_interval_seconds() -> int:
        db = SessionLocal()
        try:
            return get_scan_interval_seconds(db)
        except Exception:
            return max(60, settings.ALERT_SCAN_INTERVAL_MINUTES * 60)
        finally:
            db.close()


alert_scheduler = AlertScheduler()
