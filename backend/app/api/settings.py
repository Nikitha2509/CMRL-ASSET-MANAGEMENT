from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user, require_roles
from app.core.observability import monitor
from app.core.ws import ws_manager
from app.models.asset import AuditLog
from app.models.core import ScheduledJobRun, SystemSetting, User
from app.schemas.master import SettingOut, SettingsBulkUpdate
from app.services.lifecycle import log_audit
from app.services.scheduler import alert_scheduler
from app.services.seed import purge_operational_demo_records, seed_demo_data

router = APIRouter(prefix="/api/settings", tags=["Settings & Audit"])


@router.get("", response_model=list[SettingOut])
def list_settings(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    rows = db.query(SystemSetting).order_by(SystemSetting.category.asc(), SystemSetting.key.asc()).all()
    return [SettingOut.model_validate(r) for r in rows]


@router.put("", response_model=list[SettingOut])
def update_settings(
    payload: SettingsBulkUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN")),
):
    for key, val in payload.settings.items():
        row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
        if row:
            row.value = str(val)
        else:
            db.add(SystemSetting(key=key, value=str(val), category="GENERAL"))

    log_audit(
        db,
        user=current_user,
        action="SETTINGS_UPDATED",
        entity_type="SETTINGS",
        entity_id="SYSTEM",
        summary=f"Updated {len(payload.settings)} system settings",
        details={"keys": list(payload.settings.keys())},
    )
    db.commit()
    rows = db.query(SystemSetting).order_by(SystemSetting.category.asc(), SystemSetting.key.asc()).all()
    return [SettingOut.model_validate(r) for r in rows]


@router.get("/audit-logs")
def list_audit_logs(
    limit: int = Query(default=60, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("ADMIN")),
):
    logs = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit).all()
    return [
        {
            "id": l.id,
            "username": l.username,
            "action": l.action,
            "entity_type": l.entity_type,
            "entity_id": l.entity_id,
            "summary": l.summary,
            "details": l.details,
            "ip_address": l.ip_address,
            "created_at": l.created_at,
        }
        for l in logs
    ]


@router.post("/purge-demo-data")
def purge_demo_data_endpoint(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN")),
):
    counts = purge_operational_demo_records(db)
    seed_demo_data(db, force=True)
    log_audit(
        db,
        user=current_user,
        action="DEMO_DATA_PURGED",
        entity_type="SYSTEM",
        entity_id="ALL",
        summary="Purged all demo records and restored the 20 official CMRL laptop assets.",
        details={"purged_counts": counts},
    )
    db.commit()
    ws_manager.broadcast_sync("DATA_RESET", {"message": "Demo data purged and official CMRL assets restored"})
    return {
        "status": "success",
        "message": "Demo operational records successfully purged. 20 official CMRL laptop assets verified in production state.",
        "purged_counts": counts,
    }


@router.get("/telemetry")
def get_operational_telemetry(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("ADMIN")),
):
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
        monitor.record_failure("DATABASE", "Admin telemetry DB probe failed")
    return {
        "app_env": settings.APP_ENV,
        "database_connected": db_ok,
        "scheduler_enabled": alert_scheduler.is_enabled(),
        "metrics": monitor.snapshot(),
    }


@router.get("/scheduler-runs")
def list_scheduler_runs(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("ADMIN")),
):
    runs = db.query(ScheduledJobRun).order_by(ScheduledJobRun.started_at.desc(), ScheduledJobRun.id.desc()).limit(limit).all()
    return [
        {
            "id": r.id,
            "job_name": r.job_name,
            "trigger_type": r.trigger_type,
            "status": r.status,
            "attempt_count": r.attempt_count,
            "alerts_generated": r.alerts_generated,
            "duration_ms": r.duration_ms,
            "error_message": r.error_message,
            "started_at": r.started_at,
            "finished_at": r.finished_at,
        }
        for r in runs
    ]
