from datetime import datetime, timezone
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_roles
from app.core.observability import monitor
from app.core.ws import ws_manager
from app.models.asset import Notification
from app.models.core import ScheduledJobRun, User
from app.schemas.dashboard import NotificationOut
from app.services.alert_scanner import run_full_alert_scan
from app.services.warranty import scan_warranty_alerts

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


@router.get("")
def list_notifications(
    unread_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role_name = current_user.role.name.upper() if current_user.role else ""
    q = db.query(Notification)
    if role_name != "ADMIN":
        q = q.filter(
            or_(
                Notification.user_id == current_user.id,
                Notification.target_role == role_name,
                (Notification.user_id.is_(None) & Notification.target_role.is_(None)),
            )
        )
    if unread_only:
        q = q.filter(Notification.is_read.is_(False))

    items = q.order_by(Notification.created_at.desc()).limit(50).all()

    unread_q = db.query(Notification).filter(Notification.is_read.is_(False))
    if role_name != "ADMIN":
        unread_q = unread_q.filter(
            or_(
                Notification.user_id == current_user.id,
                Notification.target_role == role_name,
                (Notification.user_id.is_(None) & Notification.target_role.is_(None)),
            )
        )
    unread_count = unread_q.count()

    return {
        "items": [NotificationOut.model_validate(n) for n in items],
        "unread_count": unread_count,
    }


@router.post("/{notif_id}/read")
def mark_notification_read(
    notif_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    notif = db.query(Notification).filter(Notification.id == notif_id).first()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found")
    role_name = current_user.role.name.upper() if current_user.role else ""
    if role_name != "ADMIN":
        is_owner = (
            notif.user_id == current_user.id
            or notif.target_role == role_name
            or (notif.user_id is None and notif.target_role is None)
        )
        if not is_owner:
            raise HTTPException(status_code=403, detail="You do not have access to modify this notification")
    notif.is_read = True
    db.commit()
    return {"message": "Marked as read"}


@router.post("/read-all")
def mark_all_read(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    role_name = current_user.role.name.upper() if current_user.role else ""
    q = db.query(Notification).filter(Notification.is_read.is_(False))
    if role_name != "ADMIN":
        q = q.filter(
            or_(
                Notification.user_id == current_user.id,
                Notification.target_role == role_name,
                (Notification.user_id.is_(None) & Notification.target_role.is_(None)),
            )
        )
    for n in q.all():
        n.is_read = True
    db.commit()
    return {"message": "All notifications marked as read"}


@router.post("/scan-alerts")
def scan_system_alerts(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("ADMIN", "STORE_KEEPER", "TECHNICIAN")),
):
    started_at = datetime.now(timezone.utc)
    t0 = time.perf_counter()
    try:
        result = run_full_alert_scan(db)
        duration_ms = int((time.perf_counter() - t0) * 1000)
        db.add(
            ScheduledJobRun(
                job_name="ALERT_SCAN",
                trigger_type="MANUAL",
                status="SUCCESS",
                attempt_count=1,
                alerts_generated=int(result.get("alerts_generated", 0)),
                duration_ms=duration_ms,
                summary=result,
                started_at=started_at,
                finished_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
    except Exception as exc:
        db.rollback()
        monitor.record_failure("NOTIFICATION", f"Manual alert scan failed: {type(exc).__name__}")
        raise
    ws_manager.broadcast_sync("ALERTS_SCANNED", {"alerts_generated": result["alerts_generated"]})
    return result


@router.post("/scan-warranty")
def scan_warranty_notifications(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("ADMIN", "STORE_KEEPER", "TECHNICIAN")),
):
    result = scan_warranty_alerts(db)
    db.commit()
    ws_manager.broadcast_sync("WARRANTY_SCANNED", result)
    return result
