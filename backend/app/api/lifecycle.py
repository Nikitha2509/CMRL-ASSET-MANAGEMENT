import math
from datetime import date, datetime, timezone
from io import BytesIO

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.api.serializers import asset_to_out, lifecycle_event_to_out
from app.core.database import get_db
from app.core.deps import get_current_user, require_roles
from app.core.ws import ws_manager
from app.models.asset import Asset, AssetLifecycleEvent, StatusHistory
from app.models.core import Location, User
from app.models.enums import LifecycleStage
from app.schemas.asset import (
    AssetLifecycleEventOut,
    DisposalChecklistUpdate,
    LifecycleApprovalDecision,
    LifecycleTransitionRequest,
    ProcurementUpdate,
)
from app.services.export_service import export_csv_bytes, export_excel_bytes, export_pdf_bytes
from app.services.lifecycle import (
    LIFECYCLE_STAGE_TRANSITIONS,
    LIFECYCLE_TO_ASSET_STATUS,
    TERMINAL_LIFECYCLE_STAGES,
    create_notification,
    get_setting_float,
    log_audit,
    record_lifecycle_event,
    validate_lifecycle_transition,
)
from app.services.service_history import create_service_event_record
from app.services.warranty import get_warranty_alert_days

router = APIRouter(prefix="/api/lifecycle", tags=["Asset Lifecycle & Disposal"])


def _resolve_asset(db: Session, ref: str | int) -> Asset:
    q = db.query(Asset).options(
        joinedload(Asset.category),
        joinedload(Asset.vendor),
        joinedload(Asset.location),
        joinedload(Asset.department),
    )
    if isinstance(ref, int) or (isinstance(ref, str) and ref.isdigit()):
        asset = q.filter(Asset.id == int(ref)).first()
    else:
        asset = q.filter(Asset.asset_id == str(ref).strip().upper()).first()
    if not asset:
        raise HTTPException(status_code=404, detail=f"Asset '{ref}' not found")
    return asset


def _apply_stage_fields(asset: Asset, new_stage: str, payload: LifecycleTransitionRequest, approver: User | None) -> None:
    today = date.today()
    if payload.procurement_request_date:
        asset.procurement_request_date = payload.procurement_request_date
    elif new_stage == LifecycleStage.PROCUREMENT_REQUESTED.value and not asset.procurement_request_date:
        asset.procurement_request_date = today
    if payload.purchase_order_ref:
        asset.purchase_order_ref = payload.purchase_order_ref
    if payload.requisition_number:
        asset.requisition_number = payload.requisition_number
    if payload.expected_delivery_date:
        asset.expected_delivery_date = payload.expected_delivery_date
    if payload.received_date:
        asset.received_date = payload.received_date
    elif new_stage == LifecycleStage.RECEIVED.value and not asset.received_date:
        asset.received_date = today
    if payload.receiving_inspector:
        asset.receiving_inspector = payload.receiving_inspector
    if payload.commissioning_date:
        asset.commissioning_date = payload.commissioning_date
    elif new_stage == LifecycleStage.WORKING.value and not asset.commissioning_date:
        asset.commissioning_date = today
    if payload.deployment_date:
        asset.deployment_date = payload.deployment_date
    elif new_stage == LifecycleStage.ASSIGNED.value and not asset.deployment_date:
        asset.deployment_date = today
    if new_stage == LifecycleStage.RETIRED.value:
        asset.retirement_date = payload.retirement_date or asset.retirement_date or today
        asset.retirement_reason = payload.retirement_reason or payload.remarks or asset.retirement_reason
        if approver:
            asset.retirement_approved_by = approver.id
    if new_stage == LifecycleStage.DISPOSED.value:
        asset.disposal_date = payload.disposal_date or asset.disposal_date or today
        asset.disposal_method = payload.disposal_method or asset.disposal_method or "AUTHORIZED_EWASTE_RECYCLER"
        asset.disposal_vendor = payload.disposal_vendor or asset.disposal_vendor
        if payload.disposal_cost_or_recovery is not None:
            asset.disposal_cost_or_recovery = payload.disposal_cost_or_recovery
        asset.final_disposition_ref = payload.final_disposition_ref or asset.final_disposition_ref
        if payload.disposal_checklist is not None:
            asset.disposal_checklist = payload.disposal_checklist
        if approver:
            asset.disposal_approved_by = approver.id
    if new_stage == LifecycleStage.LOST.value:
        asset.retirement_date = asset.retirement_date or today
        asset.retirement_reason = payload.remarks or asset.retirement_reason


@router.get("/assets")
def list_lifecycle_assets(
    lifecycle_stage: str | None = Query(default=None),
    category_id: int | None = Query(default=None),
    location_id: int | None = Query(default=None),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    alert_days = get_warranty_alert_days(db)
    q = db.query(Asset).options(
        joinedload(Asset.category),
        joinedload(Asset.vendor),
        joinedload(Asset.location),
        joinedload(Asset.department),
    ).filter(Asset.is_archived.is_(False))

    all_assets = q.order_by(Asset.asset_id.asc()).all()
    stage_counts: dict[str, int] = {s.value: 0 for s in LifecycleStage}
    for a in all_assets:
        st = a.lifecycle_stage or "IN_STORE"
        stage_counts[st] = stage_counts.get(st, 0) + 1

    filtered = all_assets
    if lifecycle_stage:
        filtered = [a for a in filtered if a.lifecycle_stage == lifecycle_stage]
    if category_id:
        filtered = [a for a in filtered if a.category_id == category_id]
    if location_id:
        filtered = [a for a in filtered if a.location_id == location_id]
    if search:
        term = search.strip().lower()
        filtered = [
            a for a in filtered
            if term in a.asset_id.lower()
            or term in a.name.lower()
            or term in (a.purchase_order_ref or "").lower()
            or term in (a.requisition_number or "").lower()
            or term in (a.final_disposition_ref or "").lower()
        ]

    total = len(filtered)
    total_pages = max(1, math.ceil(total / page_size))
    paged = filtered[(page - 1) * page_size : page * page_size]

    pending_approvals = (
        db.query(AssetLifecycleEvent)
        .options(joinedload(AssetLifecycleEvent.asset), joinedload(AssetLifecycleEvent.location))
        .filter(AssetLifecycleEvent.approval_status == "PENDING_APPROVAL")
        .order_by(AssetLifecycleEvent.event_at.desc())
        .all()
    )

    return {
        "items": [asset_to_out(a, alert_days=alert_days) for a in paged],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "stage_counts": stage_counts,
        "pending_approvals": [
            {
                "id": ev.id,
                "asset_id": ev.asset.asset_id if ev.asset else "",
                "asset_name": ev.asset.name if ev.asset else "",
                "previous_stage": ev.previous_stage,
                "new_stage": ev.new_stage,
                "actor_name": ev.actor_name,
                "remarks": ev.remarks,
                "event_at": ev.event_at,
            }
            for ev in pending_approvals
        ],
    }


@router.get("/pending-approvals")
def list_pending_lifecycle_approvals(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    pending = (
        db.query(AssetLifecycleEvent)
        .options(joinedload(AssetLifecycleEvent.asset), joinedload(AssetLifecycleEvent.location))
        .filter(AssetLifecycleEvent.approval_status == "PENDING_APPROVAL")
        .order_by(AssetLifecycleEvent.event_at.desc())
        .all()
    )
    return [
        {
            "id": ev.id,
            "asset_db_id": ev.asset_id,
            "asset_id": ev.asset.asset_id if ev.asset else "",
            "asset_name": ev.asset.name if ev.asset else "",
            "previous_stage": ev.previous_stage,
            "new_stage": ev.new_stage,
            "location_name": ev.location_name,
            "actor_name": ev.actor_name,
            "remarks": ev.remarks,
            "details": ev.details,
            "event_at": ev.event_at,
        }
        for ev in pending
    ]


@router.get("/export")
def export_lifecycle_report(
    format: str = Query(default="csv", pattern=r"^(csv|xlsx|pdf)$"),
    lifecycle_stage: str | None = Query(default=None),
    category_id: int | None = Query(default=None),
    location_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    q = db.query(Asset).options(
        joinedload(Asset.category),
        joinedload(Asset.location),
        joinedload(Asset.department),
    ).filter(Asset.is_archived.is_(False))
    if lifecycle_stage:
        q = q.filter(Asset.lifecycle_stage == lifecycle_stage)
    if category_id:
        q = q.filter(Asset.category_id == category_id)
    if location_id:
        q = q.filter(Asset.location_id == location_id)
    assets = q.order_by(Asset.asset_id.asc()).all()

    headers = [
        "Asset ID", "Name", "Category", "Lifecycle Stage", "Status",
        "Location", "PO Ref", "Commissioned", "Retired Date", "Disposal Method", "Disposition Ref",
    ]
    rows = [
        [
            a.asset_id, a.name, a.category.name if a.category else "",
            a.lifecycle_stage, a.status, a.location.name if a.location else "",
            a.purchase_order_ref or "—",
            a.commissioning_date.isoformat() if a.commissioning_date else "—",
            a.retirement_date.isoformat() if a.retirement_date else "—",
            a.disposal_method or "—",
            a.final_disposition_ref or "—",
        ]
        for a in assets
    ]
    if format == "xlsx":
        return Response(
            content=export_excel_bytes("Asset Lifecycle & Disposal Register", headers, rows),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="cmrl_lifecycle_disposal.xlsx"'},
        )
    if format == "pdf":
        return Response(
            content=export_pdf_bytes("Asset Lifecycle & Disposal Register", headers, rows),
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="cmrl_lifecycle_disposal.pdf"'},
        )
    return Response(
        content=export_csv_bytes(headers, rows),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="cmrl_lifecycle_disposal.csv"'},
    )


@router.get("/assets/{asset_ref}")
def get_asset_lifecycle(
    asset_ref: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    asset = _resolve_asset(db, asset_ref)
    alert_days = get_warranty_alert_days(db)
    events = (
        db.query(AssetLifecycleEvent)
        .options(joinedload(AssetLifecycleEvent.location))
        .filter(AssetLifecycleEvent.asset_id == asset.id)
        .order_by(AssetLifecycleEvent.event_at.asc())
        .all()
    )
    allowed_next = sorted(LIFECYCLE_STAGE_TRANSITIONS.get(asset.lifecycle_stage, set()))
    return {
        "asset": asset_to_out(asset, alert_days=alert_days),
        "allowed_next_stages": allowed_next,
        "events": [lifecycle_event_to_out(ev) for ev in events],
        "disposal_checklist": asset.disposal_checklist or {
            "data_sanitization_wipe": False,
            "storage_media_destroyed": False,
            "accessories_recovered": False,
            "qr_tag_decommissioned": False,
            "ewaste_vendor_verified": False,
            "finance_writeoff_cleared": False,
        },
    }


@router.post("/assets/{asset_ref}/transition")
def transition_asset_lifecycle(
    asset_ref: str,
    payload: LifecycleTransitionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "STORE_KEEPER", "TECHNICIAN")),
):
    asset = _resolve_asset(db, asset_ref)
    prev_stage = asset.lifecycle_stage or "IN_STORE"
    new_stage = payload.new_stage

    validate_lifecycle_transition(prev_stage, new_stage)

    if new_stage in TERMINAL_LIFECYCLE_STAGES and (not payload.remarks or len(payload.remarks.strip()) < 3):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Remarks/reason is required when transitioning asset to terminal stage '{new_stage}'",
        )

    role_name = current_user.role.name.upper()
    proc_threshold = get_setting_float(db, "procurement_approval_threshold_inr", 100000.0)
    high_value_proc = (
        new_stage == LifecycleStage.PROCURED.value
        and asset.purchase_cost is not None
        and float(asset.purchase_cost) >= proc_threshold
    )
    requires_admin_approval = (
        (new_stage in {LifecycleStage.RETIRED.value, LifecycleStage.DISPOSED.value} and (role_name != "ADMIN" or payload.require_approval))
        or (new_stage == LifecycleStage.PROCURED.value and role_name != "ADMIN" and (payload.require_approval or high_value_proc))
    )

    if payload.location_id:
        loc = db.query(Location).filter(Location.id == payload.location_id).first()
        if not loc:
            raise HTTPException(status_code=400, detail="Target location not found")
        if not requires_admin_approval:
            asset.location_id = loc.id
            asset.location = loc

    if payload.assigned_to_name is not None and not requires_admin_approval:
        asset.assigned_to_name = payload.assigned_to_name.strip() or None

    if requires_admin_approval:
        ev = record_lifecycle_event(
            db,
            asset=asset,
            previous_stage=prev_stage,
            new_stage=new_stage,
            user=current_user,
            remarks=payload.remarks,
            approval_status="PENDING_APPROVAL",
            reference_number=payload.reference_number or payload.final_disposition_ref,
            details=payload.model_dump(mode="json", exclude_none=True),
        )
        db.flush()
        create_notification(
            db,
            title=f"Pending {new_stage} Approval: {asset.asset_id}",
            message=f"{current_user.full_name} requested {new_stage} for {asset.name} ({asset.asset_id}).",
            notification_type="DISPOSAL_APPROVAL_PENDING",
            severity="WARNING",
            entity_type="ASSET",
            entity_id=asset.asset_id,
            target_role="ADMIN",
            dedup_key=f"PENDING_LIFECYCLE:{ev.id}",
        )
        log_audit(
            db,
            user=current_user,
            action="LIFECYCLE_APPROVAL_REQUESTED",
            entity_type="ASSET",
            entity_id=asset.asset_id,
            summary=f"Requested {new_stage} approval | {asset.location.name}",
            details={"previous_stage": prev_stage, "requested_stage": new_stage},
        )
        db.commit()
        ws_manager.broadcast_sync("LIFECYCLE_PENDING", {"asset_id": asset.asset_id, "stage": new_stage})
        return {
            "status": "PENDING_APPROVAL",
            "message": f"Transition to {new_stage} queued for Admin approval",
            "event": lifecycle_event_to_out(ev),
            "asset": asset_to_out(_resolve_asset(db, asset.asset_id), alert_days=get_warranty_alert_days(db)),
        }

    # Immediate execution
    prev_status = asset.status
    target_status = LIFECYCLE_TO_ASSET_STATUS.get(new_stage, prev_status)
    asset.lifecycle_stage = new_stage
    _apply_stage_fields(asset, new_stage, payload, current_user)

    if target_status != prev_status:
        asset.status = target_status
        db.add(
            StatusHistory(
                asset_id=asset.id,
                previous_status=prev_status,
                new_status=target_status,
                changed_by=current_user.id,
                remarks=payload.remarks or f"Lifecycle transition {prev_stage} -> {new_stage}",
            )
        )

    ev = record_lifecycle_event(
        db,
        asset=asset,
        previous_stage=prev_stage,
        new_stage=new_stage,
        user=current_user,
        approved_by=current_user,
        approval_status="COMPLETED",
        reference_number=payload.reference_number or payload.final_disposition_ref or payload.purchase_order_ref,
        remarks=payload.remarks or f"Transitioned from {prev_stage} to {new_stage}",
    )

    if new_stage in {LifecycleStage.RETIRED.value, LifecycleStage.DISPOSED.value}:
        create_service_event_record(
            db,
            asset=asset,
            user=current_user,
            event_type="DISPOSAL",
            title=f"Asset {new_stage.title()} Lifecycle Record",
            description=payload.remarks or f"Asset transitioned from {prev_stage} to {new_stage}",
            actions_performed=f"Method: {asset.disposal_method or 'Decommissioned'} | Ref: {asset.final_disposition_ref or 'N/A'}",
            work_result="COMPLETED",
            status_before=prev_status,
            status_after=asset.status,
        )

    create_notification(
        db,
        title=f"Lifecycle Stage Updated: {asset.asset_id}",
        message=f"{asset.name} ({asset.asset_id}) moved {prev_stage} -> {new_stage}.",
        notification_type="LIFECYCLE_CHANGED",
        severity="WARNING" if new_stage in TERMINAL_LIFECYCLE_STAGES else "INFO",
        entity_type="ASSET",
        entity_id=asset.asset_id,
        target_role="ADMIN",
        dedup_key=f"LIFECYCLE:{asset.asset_id}:{new_stage}:{date.today().isoformat()}",
    )
    log_audit(
        db,
        user=current_user,
        action="LIFECYCLE_TRANSITIONED",
        entity_type="ASSET",
        entity_id=asset.asset_id,
        summary=f"Lifecycle {prev_stage} -> {new_stage} | {asset.location.name}",
        details={"previous_stage": prev_stage, "new_stage": new_stage, "remarks": payload.remarks},
    )
    db.commit()
    ws_manager.broadcast_sync("LIFECYCLE_UPDATED", {"asset_id": asset.asset_id, "stage": new_stage})
    return {
        "status": "COMPLETED",
        "message": f"Asset {asset.asset_id} transitioned to {new_stage}",
        "event": lifecycle_event_to_out(ev),
        "asset": asset_to_out(_resolve_asset(db, asset.asset_id), alert_days=get_warranty_alert_days(db)),
    }


@router.post("/requests/{event_id}/decision")
def decide_lifecycle_request(
    event_id: int,
    payload: LifecycleApprovalDecision,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN")),
):
    ev = (
        db.query(AssetLifecycleEvent)
        .options(joinedload(AssetLifecycleEvent.asset).joinedload(Asset.location))
        .filter(AssetLifecycleEvent.id == event_id)
        .first()
    )
    if not ev:
        raise HTTPException(status_code=404, detail="Lifecycle request not found")
    if ev.approval_status != "PENDING_APPROVAL":
        raise HTTPException(status_code=400, detail=f"Request is already {ev.approval_status}")

    asset = _resolve_asset(db, ev.asset_id)
    ev.approved_by_id = current_user.id
    ev.approved_by_name = current_user.full_name

    if payload.action == "REJECT":
        reason_text = (payload.remarks or "").strip()
        if len(reason_text) < 3:
            raise HTTPException(status_code=400, detail="Rejection reason (minimum 3 characters) is required")
        ev.approval_status = "REJECTED"
        ev.remarks = f"{ev.remarks or ''}\nRejected: {reason_text}".strip()
        if ev.actor_id:
            create_notification(
                db,
                title=f"Lifecycle Request Rejected: {asset.asset_id}",
                message=f"Request to move {asset.asset_id} to {ev.new_stage} was rejected: {reason_text}",
                notification_type="LIFECYCLE_REJECTED",
                severity="WARNING",
                entity_type="ASSET",
                entity_id=asset.asset_id,
                user_id=ev.actor_id,
            )
        log_audit(
            db,
            user=current_user,
            action="LIFECYCLE_REQUEST_REJECTED",
            entity_type="ASSET",
            entity_id=asset.asset_id,
            summary=f"Rejected {ev.new_stage} request for {asset.asset_id}",
            details={"reason": reason_text},
        )
        db.commit()
        return {"status": "REJECTED", "event": lifecycle_event_to_out(ev)}

    validate_lifecycle_transition(asset.lifecycle_stage, ev.new_stage)
    ev.approval_status = "COMPLETED"
    prev_stage = asset.lifecycle_stage
    prev_status = asset.status
    target_status = LIFECYCLE_TO_ASSET_STATUS.get(ev.new_stage, prev_status)

    details = ev.details or {}
    req_payload = LifecycleTransitionRequest(
        new_stage=ev.new_stage,
        remarks=ev.remarks,
        disposal_method=details.get("disposal_method"),
        disposal_vendor=details.get("disposal_vendor"),
        disposal_cost_or_recovery=details.get("disposal_cost_or_recovery"),
        final_disposition_ref=details.get("final_disposition_ref"),
        retirement_reason=details.get("retirement_reason") or ev.remarks,
        disposal_checklist=details.get("disposal_checklist"),
    )
    asset.lifecycle_stage = ev.new_stage
    _apply_stage_fields(asset, ev.new_stage, req_payload, current_user)

    if target_status != prev_status:
        asset.status = target_status
        db.add(
            StatusHistory(
                asset_id=asset.id,
                previous_status=prev_status,
                new_status=target_status,
                changed_by=current_user.id,
                remarks=f"Approved {ev.new_stage}: {ev.remarks or ''}".strip(),
            )
        )

    if ev.new_stage in {LifecycleStage.RETIRED.value, LifecycleStage.DISPOSED.value}:
        create_service_event_record(
            db,
            asset=asset,
            user=current_user,
            event_type="DISPOSAL",
            title=f"Approved {ev.new_stage.title()} Lifecycle Record",
            description=ev.remarks or f"Admin approved transition to {ev.new_stage}",
            work_result="COMPLETED",
            status_before=prev_status,
            status_after=asset.status,
        )

    log_audit(
        db,
        user=current_user,
        action="LIFECYCLE_REQUEST_APPROVED",
        entity_type="ASSET",
        entity_id=asset.asset_id,
        summary=f"Approved {prev_stage} -> {ev.new_stage} for {asset.asset_id}",
    )
    db.commit()
    ws_manager.broadcast_sync("LIFECYCLE_UPDATED", {"asset_id": asset.asset_id, "stage": ev.new_stage})
    return {
        "status": "COMPLETED",
        "event": lifecycle_event_to_out(ev),
        "asset": asset_to_out(_resolve_asset(db, asset.asset_id), alert_days=get_warranty_alert_days(db)),
    }


@router.put("/assets/{asset_ref}/procurement")
def update_procurement_metadata(
    asset_ref: str,
    payload: ProcurementUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "STORE_KEEPER")),
):
    asset = _resolve_asset(db, asset_ref)
    for field in [
        "procurement_request_date", "purchase_order_ref", "requisition_number",
        "expected_delivery_date", "received_date", "receiving_inspector",
        "commissioning_date", "deployment_date",
    ]:
        val = getattr(payload, field)
        if val is not None:
            setattr(asset, field, val)

    log_audit(db, user=current_user, action="PROCUREMENT_UPDATED", entity_type="ASSET", entity_id=asset.asset_id, summary=f"Updated procurement details for {asset.asset_id}")
    db.commit()
    return asset_to_out(_resolve_asset(db, asset.asset_id), alert_days=get_warranty_alert_days(db))


@router.put("/assets/{asset_ref}/disposal-checklist")
def update_disposal_checklist(
    asset_ref: str,
    payload: DisposalChecklistUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "STORE_KEEPER", "TECHNICIAN")),
):
    asset = _resolve_asset(db, asset_ref)
    asset.disposal_checklist = payload.disposal_checklist
    if payload.disposal_method is not None:
        asset.disposal_method = payload.disposal_method
    if payload.disposal_vendor is not None:
        asset.disposal_vendor = payload.disposal_vendor
    if payload.disposal_cost_or_recovery is not None:
        asset.disposal_cost_or_recovery = payload.disposal_cost_or_recovery
    if payload.final_disposition_ref is not None:
        asset.final_disposition_ref = payload.final_disposition_ref

    log_audit(db, user=current_user, action="DISPOSAL_CHECKLIST_UPDATED", entity_type="ASSET", entity_id=asset.asset_id, summary=f"Updated disposal checklist for {asset.asset_id}")
    db.commit()
    return asset_to_out(_resolve_asset(db, asset.asset_id), alert_days=get_warranty_alert_days(db))


@router.get("/assets/{asset_ref}/disposition-certificate")
def get_disposition_certificate(
    asset_ref: str,
    format: str = Query(default="json", pattern=r"^(json|pdf)$"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    asset = _resolve_asset(db, asset_ref)
    cert = {
        "certificate_id": f"CERT-DISP-{asset.asset_id}",
        "asset_id": asset.asset_id,
        "asset_name": asset.name,
        "category": asset.category.name if asset.category else "",
        "manufacturer": asset.manufacturer,
        "model": asset.model,
        "serial_number": asset.serial_number,
        "lifecycle_stage": asset.lifecycle_stage,
        "location": asset.location.name if asset.location else "",
        "purchase_date": asset.purchase_date.isoformat() if asset.purchase_date else None,
        "purchase_cost": float(asset.purchase_cost) if asset.purchase_cost is not None else None,
        "retirement_date": asset.retirement_date.isoformat() if asset.retirement_date else None,
        "retirement_reason": asset.retirement_reason,
        "disposal_date": asset.disposal_date.isoformat() if asset.disposal_date else None,
        "disposal_method": asset.disposal_method,
        "disposal_vendor": asset.disposal_vendor,
        "disposal_cost_or_recovery": float(asset.disposal_cost_or_recovery) if asset.disposal_cost_or_recovery is not None else None,
        "final_disposition_ref": asset.final_disposition_ref,
        "retirement_approved_by": asset.retirement_approver.full_name if asset.retirement_approver else None,
        "disposal_approved_by": asset.disposal_approver.full_name if asset.disposal_approver else None,
        "disposal_checklist": asset.disposal_checklist or {},
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    if format == "json":
        return cert

    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36)
    styles = getSampleStyleSheet()
    elements = [
        Paragraph("<b>CMRL HEAD OFFICE (NANDANAM) — ASSET DISPOSITION CERTIFICATE</b>", styles["Title"]),
        Paragraph(f"Certificate Reference: {cert['certificate_id']} | Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}", styles["Normal"]),
        Spacer(1, 14),
    ]
    rows = [
        ["Field", "Details"],
        ["Permanent Asset ID", cert["asset_id"]],
        ["Asset Name", cert["asset_name"]],
        ["Category / Model", f"{cert['category']} — {cert['manufacturer']} {cert['model']}"],
        ["Serial Number", cert["serial_number"]],
        ["Current Lifecycle Stage", cert["lifecycle_stage"]],
        ["Retirement Date & Reason", f"{cert['retirement_date'] or '—'} | {cert['retirement_reason'] or '—'}"],
        ["Disposal Date & Method", f"{cert['disposal_date'] or '—'} | {cert['disposal_method'] or '—'}"],
        ["Disposal Vendor / Buyer", cert["disposal_vendor"] or "—"],
        ["Cost / Recovery (INR)", str(cert["disposal_cost_or_recovery"] if cert["disposal_cost_or_recovery"] is not None else "—")],
        ["Final Disposition Reference", cert["final_disposition_ref"] or "—"],
        ["Retirement Approver", cert["retirement_approved_by"] or "—"],
        ["Disposal Approver", cert["disposal_approved_by"] or "—"],
    ]
    for k, v in (cert["disposal_checklist"] or {}).items():
        rows.append([f"Checklist: {k.replace('_', ' ').title()}", "VERIFIED" if v else "PENDING"])

    tbl = Table(rows, colWidths=[190, 320])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F2942")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("PADDING", (0, 0), (-1, -1), 6),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
            ]
        )
    )
    elements.append(tbl)
    doc.build(elements)
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{asset.asset_id}_disposition_certificate.pdf"'},
    )
