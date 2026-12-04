from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.asset import Asset, AssetLifecycleEvent, AuditLog, Notification, StatusHistory
from app.models.core import SystemSetting, User
from app.models.enums import AssetStatus, LifecycleStage

ALLOWED_STATUS_TRANSITIONS: dict[str, set[str]] = {
    AssetStatus.IN_STORE.value: {
        AssetStatus.WORKING.value,
        AssetStatus.NOT_WORKING.value,
        AssetStatus.UNDER_REPAIR.value,
        AssetStatus.RETIRED.value,
        AssetStatus.IN_STORE.value,
    },
    AssetStatus.WORKING.value: {
        AssetStatus.NOT_WORKING.value,
        AssetStatus.IN_STORE.value,
        AssetStatus.UNDER_REPAIR.value,
        AssetStatus.RETIRED.value,
        AssetStatus.WORKING.value,
    },
    AssetStatus.NOT_WORKING.value: {
        AssetStatus.UNDER_REPAIR.value,
        AssetStatus.WORKING.value,
        AssetStatus.IN_STORE.value,
        AssetStatus.RETIRED.value,
        AssetStatus.NOT_WORKING.value,
    },
    AssetStatus.UNDER_REPAIR.value: {
        AssetStatus.WORKING.value,
        AssetStatus.IN_STORE.value,
        AssetStatus.NOT_WORKING.value,
        AssetStatus.RETIRED.value,
        AssetStatus.UNDER_REPAIR.value,
    },
    AssetStatus.RETIRED.value: {
        AssetStatus.RETIRED.value,
    },
}

LIFECYCLE_STAGE_TRANSITIONS: dict[str, set[str]] = {
    LifecycleStage.PLANNED.value: {
        LifecycleStage.PROCUREMENT_REQUESTED.value,
        LifecycleStage.PROCURED.value,
        LifecycleStage.IN_STORE.value,
        LifecycleStage.RETIRED.value,
    },
    LifecycleStage.PROCUREMENT_REQUESTED.value: {
        LifecycleStage.PROCURED.value,
        LifecycleStage.RECEIVED.value,
        LifecycleStage.IN_STORE.value,
        LifecycleStage.RETIRED.value,
    },
    LifecycleStage.PROCURED.value: {
        LifecycleStage.RECEIVED.value,
        LifecycleStage.IN_STORE.value,
        LifecycleStage.DAMAGED.value,
        LifecycleStage.RETIRED.value,
    },
    LifecycleStage.RECEIVED.value: {
        LifecycleStage.IN_STORE.value,
        LifecycleStage.ASSIGNED.value,
        LifecycleStage.WORKING.value,
        LifecycleStage.DAMAGED.value,
        LifecycleStage.RETIRED.value,
    },
    LifecycleStage.IN_STORE.value: {
        LifecycleStage.ASSIGNED.value,
        LifecycleStage.WORKING.value,
        LifecycleStage.UNDER_REPAIR.value,
        LifecycleStage.DAMAGED.value,
        LifecycleStage.RETIRED.value,
        LifecycleStage.LOST.value,
    },
    LifecycleStage.ASSIGNED.value: {
        LifecycleStage.WORKING.value,
        LifecycleStage.IN_STORE.value,
        LifecycleStage.UNDER_REPAIR.value,
        LifecycleStage.DAMAGED.value,
        LifecycleStage.RETIRED.value,
        LifecycleStage.LOST.value,
    },
    LifecycleStage.WORKING.value: {
        LifecycleStage.ASSIGNED.value,
        LifecycleStage.IN_STORE.value,
        LifecycleStage.UNDER_REPAIR.value,
        LifecycleStage.DAMAGED.value,
        LifecycleStage.RETIRED.value,
        LifecycleStage.LOST.value,
    },
    LifecycleStage.UNDER_REPAIR.value: {
        LifecycleStage.WORKING.value,
        LifecycleStage.ASSIGNED.value,
        LifecycleStage.IN_STORE.value,
        LifecycleStage.DAMAGED.value,
        LifecycleStage.RETIRED.value,
        LifecycleStage.LOST.value,
    },
    LifecycleStage.DAMAGED.value: {
        LifecycleStage.UNDER_REPAIR.value,
        LifecycleStage.WORKING.value,
        LifecycleStage.IN_STORE.value,
        LifecycleStage.RETIRED.value,
        LifecycleStage.DISPOSED.value,
        LifecycleStage.LOST.value,
    },
    LifecycleStage.RETIRED.value: {
        LifecycleStage.DISPOSED.value,
    },
    LifecycleStage.DISPOSED.value: set(),
    LifecycleStage.LOST.value: set(),
}

TERMINAL_LIFECYCLE_STAGES = {
    LifecycleStage.RETIRED.value,
    LifecycleStage.DISPOSED.value,
    LifecycleStage.LOST.value,
}

LIFECYCLE_TO_ASSET_STATUS: dict[str, str] = {
    LifecycleStage.PLANNED.value: AssetStatus.IN_STORE.value,
    LifecycleStage.PROCUREMENT_REQUESTED.value: AssetStatus.IN_STORE.value,
    LifecycleStage.PROCURED.value: AssetStatus.IN_STORE.value,
    LifecycleStage.RECEIVED.value: AssetStatus.IN_STORE.value,
    LifecycleStage.IN_STORE.value: AssetStatus.IN_STORE.value,
    LifecycleStage.ASSIGNED.value: AssetStatus.WORKING.value,
    LifecycleStage.WORKING.value: AssetStatus.WORKING.value,
    LifecycleStage.UNDER_REPAIR.value: AssetStatus.UNDER_REPAIR.value,
    LifecycleStage.DAMAGED.value: AssetStatus.NOT_WORKING.value,
    LifecycleStage.RETIRED.value: AssetStatus.RETIRED.value,
    LifecycleStage.DISPOSED.value: AssetStatus.RETIRED.value,
    LifecycleStage.LOST.value: AssetStatus.RETIRED.value,
}

STATUS_TO_LIFECYCLE: dict[str, str] = {
    AssetStatus.IN_STORE.value: LifecycleStage.IN_STORE.value,
    AssetStatus.WORKING.value: LifecycleStage.WORKING.value,
    AssetStatus.NOT_WORKING.value: LifecycleStage.DAMAGED.value,
    AssetStatus.UNDER_REPAIR.value: LifecycleStage.UNDER_REPAIR.value,
    AssetStatus.RETIRED.value: LifecycleStage.RETIRED.value,
}


def get_setting_str(db: Session, key: str, default: str = "") -> str:
    row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    return row.value if row and row.value is not None else default


def get_setting_int(db: Session, key: str, default: int) -> int:
    raw = get_setting_str(db, key, str(default))
    try:
        return int(float(raw.strip()))
    except Exception:
        return default


def get_setting_float(db: Session, key: str, default: float) -> float:
    raw = get_setting_str(db, key, str(default))
    try:
        return float(raw.strip())
    except Exception:
        return default


def validate_status_transition(current_status: str, new_status: str) -> None:
    allowed = ALLOWED_STATUS_TRANSITIONS.get(current_status, set())
    if new_status not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid asset lifecycle transition from '{current_status}' to '{new_status}'",
        )


def validate_lifecycle_transition(current_stage: str, new_stage: str) -> None:
    if current_stage == new_stage:
        return
    if current_stage in {LifecycleStage.DISPOSED.value, LifecycleStage.LOST.value}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Asset is in terminal stage '{current_stage}' and cannot transition to '{new_stage}'",
        )
    allowed = LIFECYCLE_STAGE_TRANSITIONS.get(current_stage, set())
    if new_stage not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid lifecycle stage transition from '{current_stage}' to '{new_stage}'",
        )


def record_lifecycle_event(
    db: Session,
    asset: Asset,
    previous_stage: str | None,
    new_stage: str,
    user: User | None,
    remarks: str | None = None,
    approval_status: str = "COMPLETED",
    approved_by: User | None = None,
    reference_number: str | None = None,
    details: dict[str, Any] | None = None,
    event_at: datetime | None = None,
) -> AssetLifecycleEvent:
    loc_name = asset.location.name if asset.location else None
    ev = AssetLifecycleEvent(
        asset_id=asset.id,
        previous_stage=previous_stage,
        new_stage=new_stage,
        location_id=asset.location_id,
        location_name=loc_name,
        custodian_name=asset.assigned_to_name,
        custodian_user_id=asset.assigned_to_user_id,
        actor_id=user.id if user else None,
        actor_name=user.full_name if user else "System",
        approved_by_id=approved_by.id if approved_by else (user.id if approval_status == "COMPLETED" and user else None),
        approved_by_name=approved_by.full_name if approved_by else (user.full_name if approval_status == "COMPLETED" and user else None),
        approval_status=approval_status,
        reference_number=reference_number,
        remarks=remarks,
        details=details or {},
        event_at=event_at or datetime.now(timezone.utc),
    )
    db.add(ev)
    return ev


def change_asset_status(
    db: Session,
    asset: Asset,
    new_status: str,
    user: User | None,
    remarks: str,
    lifecycle_stage_override: str | None = None,
) -> StatusHistory:
    if asset.lifecycle_stage in {LifecycleStage.DISPOSED.value, LifecycleStage.LOST.value} and new_status != AssetStatus.RETIRED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot change status of {asset.lifecycle_stage} asset '{asset.asset_id}'",
        )

    prev_status = asset.status
    validate_status_transition(prev_status, new_status)

    asset.status = new_status
    history = StatusHistory(
        asset_id=asset.id,
        previous_status=prev_status,
        new_status=new_status,
        changed_by=user.id if user else None,
        remarks=remarks,
    )
    db.add(history)

    prev_stage = asset.lifecycle_stage
    target_stage = lifecycle_stage_override or STATUS_TO_LIFECYCLE.get(new_status, prev_stage)
    if prev_stage not in {LifecycleStage.DISPOSED.value, LifecycleStage.LOST.value} and target_stage != prev_stage:
        asset.lifecycle_stage = target_stage
        record_lifecycle_event(
            db,
            asset=asset,
            previous_stage=prev_stage,
            new_stage=target_stage,
            user=user,
            remarks=remarks,
        )

    return history


def log_audit(
    db: Session,
    user: User | None,
    action: str,
    entity_type: str,
    entity_id: str,
    summary: str,
    details: dict | None = None,
    ip_address: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        user_id=user.id if user else None,
        username=user.username if user else "system",
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        summary=summary[:255],
        details=details or {},
        ip_address=ip_address,
    )
    db.add(entry)
    return entry


def create_notification(
    db: Session,
    title: str,
    message: str,
    notification_type: str,
    severity: str = "INFO",
    entity_type: str | None = None,
    entity_id: str | None = None,
    user_id: int | None = None,
    target_role: str | None = None,
    dedup_key: str | None = None,
    dedup_unread_only: bool = False,
) -> Notification | None:
    if dedup_key:
        q = db.query(Notification).filter(Notification.dedup_key == dedup_key)
        if dedup_unread_only:
            q = q.filter(Notification.is_read.is_(False))
        if q.first():
            return None

    notif = Notification(
        user_id=user_id,
        target_role=target_role,
        title=title[:160],
        message=message,
        notification_type=notification_type,
        severity=severity,
        entity_type=entity_type,
        entity_id=entity_id,
        dedup_key=dedup_key,
    )
    db.add(notif)
    return notif
