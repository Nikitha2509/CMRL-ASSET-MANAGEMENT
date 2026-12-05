import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import asc, desc, or_
from sqlalchemy.orm import Session, joinedload

from app.api.serializers import asset_to_out, lifecycle_event_to_out, movement_to_out, ticket_to_out
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user, require_roles
from app.core.ws import ws_manager
from app.models.asset import Asset, AssetCategory, AssetLifecycleEvent, Attachment, StatusHistory
from app.models.core import Location, User
from app.models.enums import AssetStatus, InventoryTransactionType, LifecycleStage
from app.models.operations import AssetMovement, InventoryTransaction, MaintenanceTicket
from app.models.service_history import ServiceEvent
from app.schemas.asset import (
    AssetCreate,
    AssetJourneyEvent,
    AssetListResponse,
    AssetOut,
    AssetStatusChange,
    AssetUpdate,
    StatusHistoryOut,
    WarrantyUpdate,
)
from app.services.asset_import import (
    IMPORT_TEMPLATE_HEADERS,
    IMPORT_TEMPLATE_SAMPLE,
    commit_asset_import,
    preview_asset_import,
    run_data_quality_checks,
)
from app.services.export_service import export_csv_bytes, export_excel_bytes
from app.services.id_generator import generate_asset_id, generate_transaction_number
from app.services.lifecycle import change_asset_status, create_notification, log_audit, record_lifecycle_event
from app.services.qr_service import build_qr_payload, ensure_asset_qr_file, generate_qr_bytes
from app.services.replacement import analyze_asset_replacement, get_replacement_rules
from app.services.service_history import create_service_event_record, service_event_to_out
from app.services.warranty import (
    build_warranty_summary,
    check_single_asset_warranty_notification,
    compute_warranty_state,
    get_warranty_alert_days,
)

router = APIRouter(prefix="/api/assets", tags=["Assets & QR"])

ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_DOC_EXTS = {".pdf", ".png", ".jpg", ".jpeg"}


def _lookup_asset(db: Session, asset_ref: str) -> Asset:
    query = db.query(Asset).options(
        joinedload(Asset.category),
        joinedload(Asset.vendor),
        joinedload(Asset.location),
        joinedload(Asset.department),
    )
    if asset_ref.isdigit():
        asset = query.filter(Asset.id == int(asset_ref)).first()
    else:
        asset = query.filter(Asset.asset_id == asset_ref.strip().upper()).first()
    if not asset:
        raise HTTPException(status_code=404, detail=f"Asset '{asset_ref}' not found")
    return asset


def _save_upload(file: UploadFile, allowed_exts: set[str], subdir: str) -> tuple[str, str, int]:
    ext = Path(file.filename or "").suffix.lower()
    if ext not in allowed_exts:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(allowed_exts))}",
        )
    content = file.file.read()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(status_code=400, detail=f"File exceeds {settings.MAX_UPLOAD_SIZE_MB} MB limit")

    folder = settings.upload_path / subdir
    folder.mkdir(parents=True, exist_ok=True)
    safe_name = f"{uuid4().hex}{ext}"
    target = folder / safe_name
    target.write_bytes(content)
    return f"/static/uploads/{subdir}/{safe_name}", file.content_type or "application/octet-stream", len(content)


@router.get("", response_model=AssetListResponse)
def list_assets(
    search: str | None = Query(default=None),
    category_id: int | None = Query(default=None),
    location_id: int | None = Query(default=None),
    department_id: int | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    lifecycle_stage: str | None = Query(default=None),
    warranty_state: str | None = Query(default=None),
    warranty_expiring_days: int | None = Query(default=None),
    include_archived: bool = Query(default=False),
    sort_by: str = Query(default="created_at"),
    sort_dir: str = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    alert_days = get_warranty_alert_days(db)
    query = db.query(Asset).options(
        joinedload(Asset.category),
        joinedload(Asset.vendor),
        joinedload(Asset.location),
        joinedload(Asset.department),
    )
    if not include_archived:
        query = query.filter(Asset.is_archived.is_(False))
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Asset.asset_id.ilike(term),
                Asset.name.ilike(term),
                Asset.serial_number.ilike(term),
                Asset.manufacturer.ilike(term),
                Asset.model.ilike(term),
                Asset.assigned_to_name.ilike(term),
                Asset.description.ilike(term),
                Asset.remarks.ilike(term),
                Asset.warranty_provider.ilike(term),
            )
        )
    if category_id:
        query = query.filter(Asset.category_id == category_id)
    if location_id:
        query = query.filter(Asset.location_id == location_id)
    if department_id:
        query = query.filter(Asset.department_id == department_id)
    if status_filter:
        query = query.filter(Asset.status == status_filter)
    if lifecycle_stage:
        query = query.filter(Asset.lifecycle_stage == lifecycle_stage)
    if warranty_expiring_days is not None:
        cutoff = date.today() + timedelta(days=warranty_expiring_days)
        query = query.filter(Asset.warranty_end.is_not(None), Asset.warranty_end <= cutoff, Asset.status != "RETIRED")

    sort_map = {
        "asset_id": Asset.asset_id,
        "name": Asset.name,
        "status": Asset.status,
        "lifecycle_stage": Asset.lifecycle_stage,
        "warranty_end": Asset.warranty_end,
        "created_at": Asset.created_at,
        "updated_at": Asset.updated_at,
    }
    sort_col = sort_map.get(sort_by, Asset.created_at)
    query = query.order_by(asc(sort_col) if sort_dir.lower() == "asc" else desc(sort_col))

    if warranty_state:
        all_rows = query.all()
        target_ws = warranty_state.strip().upper()
        filtered_rows = [
            a for a in all_rows if compute_warranty_state(a, alert_days=alert_days)[0] == target_ws
        ]
        total = len(filtered_rows)
        total_pages = max(1, math.ceil(total / page_size))
        items = filtered_rows[(page - 1) * page_size : page * page_size]
    else:
        total = query.count()
        total_pages = max(1, math.ceil(total / page_size))
        items = query.offset((page - 1) * page_size).limit(page_size).all()

    return AssetListResponse(
        items=[asset_to_out(a, alert_days=alert_days) for a in items],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/warranty-expiry")
def get_warranty_expiry_overview(
    days: int | None = Query(default=None, ge=1, le=3650),
    state: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    summary = build_warranty_summary(db, days=days)
    if state:
        target = state.strip().upper()
        summary["items"] = [r for r in summary["items"] if r["warranty_state"] == target]
    return summary


class AssetImportCommitRequest(BaseModel):
    confirm_token: str = Field(..., min_length=16)


@router.get("/data-quality")
def get_asset_data_quality(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return run_data_quality_checks(db)


@router.get("/import/template")
def download_import_template(
    _: User = Depends(require_roles("ADMIN", "STORE_KEEPER")),
):
    return Response(
        content=export_csv_bytes(IMPORT_TEMPLATE_HEADERS, [IMPORT_TEMPLATE_SAMPLE]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="cmrl_asset_import_template.csv"'},
    )


@router.post("/import/preview")
def preview_bulk_asset_import(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "STORE_KEEPER")),
):
    return preview_asset_import(db, file, current_user)


@router.post("/import/commit", status_code=status.HTTP_201_CREATED)
def commit_bulk_asset_import(
    payload: AssetImportCommitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "STORE_KEEPER")),
):
    res = commit_asset_import(db, payload.confirm_token, current_user)
    ws_manager.broadcast_sync("ASSET_IMPORTED", res)
    return res


@router.get("/export")
def export_assets(
    format: str = Query(default="csv", pattern=r"^(csv|xlsx)$"),
    search: str | None = Query(default=None),
    category_id: int | None = Query(default=None),
    location_id: int | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    query = db.query(Asset).options(
        joinedload(Asset.category),
        joinedload(Asset.location),
        joinedload(Asset.vendor),
        joinedload(Asset.department),
    ).filter(Asset.is_archived.is_(False))
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Asset.asset_id.ilike(term),
                Asset.name.ilike(term),
                Asset.serial_number.ilike(term),
                Asset.manufacturer.ilike(term),
                Asset.model.ilike(term),
                Asset.assigned_to_name.ilike(term),
                Asset.description.ilike(term),
                Asset.remarks.ilike(term),
            )
        )
    if category_id:
        query = query.filter(Asset.category_id == category_id)
    if location_id:
        query = query.filter(Asset.location_id == location_id)
    if status_filter:
        query = query.filter(Asset.status == status_filter)

    assets = query.order_by(Asset.asset_id.asc()).all()
    headers = [
        "Asset ID", "Asset Name", "Category", "Manufacturer", "Model",
        "Serial Number", "Location", "Department", "Assigned To", "Status", "Warranty End",
    ]
    rows = [
        [
            a.asset_id,
            a.name,
            a.category.name if a.category else "",
            a.manufacturer,
            a.model,
            a.serial_number,
            a.location.name if a.location else "",
            a.department.name if a.department else "",
            a.assigned_to_name or "",
            a.status,
            a.warranty_end.isoformat() if a.warranty_end else "",
        ]
        for a in assets
    ]
    if format == "xlsx":
        data = export_excel_bytes("IT Asset Register", headers, rows)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="cmrl_assets.xlsx"'},
        )
    data = export_csv_bytes(headers, rows)
    return Response(
        content=data,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="cmrl_assets.csv"'},
    )


@router.post("", response_model=AssetOut, status_code=status.HTTP_201_CREATED)
def register_asset(
    payload: AssetCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "STORE_KEEPER")),
):
    category = db.query(AssetCategory).filter(AssetCategory.id == payload.category_id).first()
    if not category:
        raise HTTPException(status_code=400, detail="Invalid asset category")

    location = db.query(Location).filter(Location.id == payload.location_id).first()
    if not location:
        raise HTTPException(status_code=400, detail="Invalid location")

    dup_sn = db.query(Asset).filter(Asset.serial_number == payload.serial_number.strip()).first()
    if dup_sn:
        raise HTTPException(
            status_code=409,
            detail=f"Serial number '{payload.serial_number}' is already registered under {dup_sn.asset_id}",
        )

    permanent_asset_id = generate_asset_id(db, category.code)
    qr_payload = build_qr_payload(permanent_asset_id)
    qr_image_url = ensure_asset_qr_file(permanent_asset_id, category.code)

    initial_stage = payload.lifecycle_stage or LifecycleStage.IN_STORE.value
    asset = Asset(
        asset_id=permanent_asset_id,
        name=payload.name.strip(),
        category_id=category.id,
        manufacturer=payload.manufacturer.strip(),
        model=payload.model.strip(),
        serial_number=payload.serial_number.strip(),
        purchase_date=payload.purchase_date,
        purchase_cost=payload.purchase_cost,
        warranty_start=payload.warranty_start,
        warranty_end=payload.warranty_end,
        warranty_provider=payload.warranty_provider,
        warranty_type=payload.warranty_type,
        warranty_coverage=payload.warranty_coverage,
        warranty_contact=payload.warranty_contact,
        warranty_claim_number=payload.warranty_claim_number,
        warranty_terms=payload.warranty_terms,
        vendor_id=payload.vendor_id,
        location_id=location.id,
        department_id=payload.department_id,
        assigned_to_name=payload.assigned_to_name,
        assigned_to_user_id=payload.assigned_to_user_id,
        status=AssetStatus.IN_STORE.value,
        lifecycle_stage=initial_stage,
        procurement_request_date=payload.procurement_request_date,
        purchase_order_ref=payload.purchase_order_ref,
        requisition_number=payload.requisition_number,
        expected_delivery_date=payload.expected_delivery_date,
        received_date=payload.received_date,
        receiving_inspector=payload.receiving_inspector,
        useful_life_years=payload.useful_life_years,
        description=payload.description,
        remarks=payload.remarks,
        qr_code_data=qr_payload,
        qr_image_path=qr_image_url,
        created_by=current_user.id,
    )
    db.add(asset)
    db.flush()

    db.add(
        StatusHistory(
            asset_id=asset.id,
            previous_status=None,
            new_status=AssetStatus.IN_STORE.value,
            changed_by=current_user.id,
            remarks=f"Asset registered into CMRL ITAM at {location.name}",
        )
    )
    record_lifecycle_event(
        db,
        asset=asset,
        previous_stage=None,
        new_stage=initial_stage,
        user=current_user,
        reference_number=payload.purchase_order_ref or payload.requisition_number,
        remarks=f"Asset registered into CMRL ITAM at {location.name}",
    )
    db.add(
        InventoryTransaction(
            transaction_number=generate_transaction_number(db),
            asset_id=asset.id,
            category_id=category.id,
            location_id=location.id,
            transaction_type=InventoryTransactionType.STOCK_IN.value,
            quantity=1,
            issued_to=payload.assigned_to_name,
            performed_by=current_user.id,
            remarks="Initial registration stock-in",
        )
    )
    log_audit(
        db,
        user=current_user,
        action="ASSET_REGISTERED",
        entity_type="ASSET",
        entity_id=permanent_asset_id,
        summary=f"Asset registered | {location.name}",
        details={"location": location.name, "category": category.code, "name": asset.name},
    )
    check_single_asset_warranty_notification(db, asset)

    db.commit()
    ws_manager.broadcast_sync("ASSET_REGISTERED", {"asset_id": permanent_asset_id, "location": location.name})

    created = _lookup_asset(db, permanent_asset_id)
    return asset_to_out(created, alert_days=get_warranty_alert_days(db))


@router.post("/{asset_ref}/attachments")
def upload_asset_attachments(
    asset_ref: str,
    photo: UploadFile | None = File(default=None),
    invoice: UploadFile | None = File(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "STORE_KEEPER")),
):
    asset = _lookup_asset(db, asset_ref)
    updated_fields: list[str] = []

    if photo:
        url, mime, size = _save_upload(photo, ALLOWED_IMAGE_EXTS, "assets")
        asset.photo_path = url
        db.add(
            Attachment(
                entity_type="ASSET_PHOTO",
                entity_id=asset.id,
                file_name=photo.filename or "photo",
                stored_path=url,
                mime_type=mime,
                file_size=size,
                uploaded_by=current_user.id,
            )
        )
        updated_fields.append("photo")

    if invoice:
        url, mime, size = _save_upload(invoice, ALLOWED_DOC_EXTS, "invoices")
        asset.invoice_path = url
        db.add(
            Attachment(
                entity_type="ASSET_INVOICE",
                entity_id=asset.id,
                file_name=invoice.filename or "invoice",
                stored_path=url,
                mime_type=mime,
                file_size=size,
                uploaded_by=current_user.id,
            )
        )
        updated_fields.append("invoice")

    if not updated_fields:
        raise HTTPException(status_code=400, detail="No valid file uploaded")

    log_audit(
        db,
        user=current_user,
        action="ASSET_ATTACHMENT_UPLOADED",
        entity_type="ASSET",
        entity_id=asset.asset_id,
        summary=f"Attachments uploaded ({', '.join(updated_fields)}) | {asset.location.name}",
        details={"location": asset.location.name, "files": updated_fields},
    )
    db.commit()
    return asset_to_out(_lookup_asset(db, asset.asset_id))


@router.get("/{asset_ref}/detail")
def get_asset_detail(
    asset_ref: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    asset = _lookup_asset(db, asset_ref)

    status_hist = (
        db.query(StatusHistory)
        .options(joinedload(StatusHistory.user))
        .filter(StatusHistory.asset_id == asset.id)
        .order_by(StatusHistory.changed_at.asc())
        .all()
    )
    tickets = (
        db.query(MaintenanceTicket)
        .options(
            joinedload(MaintenanceTicket.asset).joinedload(Asset.category),
            joinedload(MaintenanceTicket.location),
            joinedload(MaintenanceTicket.reporter),
            joinedload(MaintenanceTicket.technician),
            joinedload(MaintenanceTicket.updates),
        )
        .filter(MaintenanceTicket.asset_id == asset.id)
        .order_by(MaintenanceTicket.reported_at.desc())
        .all()
    )
    movements = (
        db.query(AssetMovement)
        .options(
            joinedload(AssetMovement.asset).joinedload(Asset.category),
            joinedload(AssetMovement.from_location),
            joinedload(AssetMovement.to_location),
            joinedload(AssetMovement.requester),
            joinedload(AssetMovement.approver),
        )
        .filter(AssetMovement.asset_id == asset.id)
        .order_by(AssetMovement.created_at.desc())
        .all()
    )
    attachments = (
        db.query(Attachment)
        .filter(
            Attachment.entity_id == asset.id,
            Attachment.entity_type.in_(["ASSET_PHOTO", "ASSET_INVOICE", "WARRANTY_CONTRACT", "DISPOSAL_DOC"]),
        )
        .order_by(Attachment.created_at.desc())
        .all()
    )
    service_events = (
        db.query(ServiceEvent)
        .options(
            joinedload(ServiceEvent.asset).joinedload(Asset.category),
            joinedload(ServiceEvent.asset).joinedload(Asset.location),
            joinedload(ServiceEvent.ticket),
            joinedload(ServiceEvent.technician),
            joinedload(ServiceEvent.vendor),
            joinedload(ServiceEvent.creator),
            joinedload(ServiceEvent.parts_used),
        )
        .filter(ServiceEvent.asset_id == asset.id, ServiceEvent.is_archived.is_(False))
        .order_by(ServiceEvent.event_timestamp.desc())
        .all()
    )
    lifecycle_events = (
        db.query(AssetLifecycleEvent)
        .options(joinedload(AssetLifecycleEvent.location))
        .filter(AssetLifecycleEvent.asset_id == asset.id)
        .order_by(AssetLifecycleEvent.event_at.asc())
        .all()
    )

    journey: list[AssetJourneyEvent] = []
    for sh in status_hist:
        label = "Registered (In Store)" if sh.previous_status is None else f"{sh.previous_status.replace('_', ' ')} -> {sh.new_status.replace('_', ' ')}"
        journey.append(
            AssetJourneyEvent(
                id=f"sh-{sh.id}",
                event_type="STATUS",
                title=label,
                subtitle=sh.new_status,
                timestamp=sh.changed_at,
                actor_name=sh.user.full_name if sh.user else "System",
                status=sh.new_status,
                remarks=sh.remarks,
            )
        )
    for mv in movements:
        journey.append(
            AssetJourneyEvent(
                id=f"mv-{mv.id}",
                event_type="MOVEMENT",
                title=f"Transferred: {mv.from_location.name} -> {mv.to_location.name}",
                subtitle=f"{mv.movement_number} ({mv.approval_status})",
                timestamp=mv.created_at,
                actor_name=mv.requester.full_name if mv.requester else "System",
                status=mv.approval_status,
                remarks=mv.reason,
            )
        )
    for tkt in tickets:
        journey.append(
            AssetJourneyEvent(
                id=f"tkt-{tkt.id}",
                event_type="TICKET",
                title=f"Ticket {tkt.ticket_number}: {tkt.fault_category}",
                subtitle=f"Priority: {tkt.priority} | Status: {tkt.status}",
                timestamp=tkt.reported_at,
                actor_name=tkt.reporter.full_name if tkt.reporter else "System",
                status=tkt.status,
                remarks=tkt.description,
            )
        )
    for se in service_events:
        journey.append(
            AssetJourneyEvent(
                id=f"srv-{se.id}",
                event_type="SERVICE",
                title=f"Service {se.service_number} ({se.event_type.replace('_', ' ')}): {se.title}",
                subtitle=f"Cost: INR {se.total_cost} | Result: {se.work_result}",
                timestamp=se.event_timestamp,
                actor_name=(se.technician.full_name if se.technician else None) or se.service_provider or (se.creator.full_name if se.creator else "System"),
                status=se.status_after or se.work_result,
                remarks=se.actions_performed or se.description,
            )
        )

    journey.sort(key=lambda e: e.timestamp.replace(tzinfo=timezone.utc) if e.timestamp.tzinfo is None else e.timestamp)

    alert_days = get_warranty_alert_days(db)
    replacement_summary = analyze_asset_replacement(asset, service_events, get_replacement_rules(db), alert_days=alert_days)

    return {
        "asset": asset_to_out(asset, alert_days=alert_days),
        "status_history": [
            StatusHistoryOut(
                id=sh.id,
                previous_status=sh.previous_status,
                new_status=sh.new_status,
                changed_by=sh.changed_by,
                changed_by_name=sh.user.full_name if sh.user else "System",
                remarks=sh.remarks,
                changed_at=sh.changed_at,
            )
            for sh in reversed(status_hist)
        ],
        "tickets": [ticket_to_out(t) for t in tickets],
        "movements": [movement_to_out(m) for m in movements],
        "service_history": [service_event_to_out(db, se) for se in service_events],
        "lifecycle_events": [lifecycle_event_to_out(ev) for ev in lifecycle_events],
        "replacement_analysis": replacement_summary,
        "attachments": [
            {
                "id": att.id,
                "entity_type": att.entity_type,
                "file_name": att.file_name,
                "url": att.stored_path,
                "mime_type": att.mime_type,
                "file_size": att.file_size,
                "created_at": att.created_at,
            }
            for att in attachments
        ],
        "journey": journey,
    }


@router.get("/{asset_ref}", response_model=AssetOut)
def get_asset(
    asset_ref: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return asset_to_out(_lookup_asset(db, asset_ref), alert_days=get_warranty_alert_days(db))


@router.put("/{asset_ref}", response_model=AssetOut)
def update_asset(
    asset_ref: str,
    payload: AssetUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "STORE_KEEPER")),
):
    asset = _lookup_asset(db, asset_ref)
    if payload.serial_number and payload.serial_number.strip() != asset.serial_number:
        dup = db.query(Asset).filter(Asset.serial_number == payload.serial_number.strip(), Asset.id != asset.id).first()
        if dup:
            raise HTTPException(status_code=409, detail=f"Serial number already used by {dup.asset_id}")

    for field in [
        "name", "manufacturer", "model", "serial_number", "purchase_date",
        "purchase_cost", "warranty_start", "warranty_end", "warranty_provider",
        "warranty_type", "warranty_coverage", "warranty_contact",
        "warranty_claim_number", "warranty_terms", "vendor_id",
        "department_id", "assigned_to_name", "assigned_to_user_id",
        "useful_life_years", "replacement_cost_override", "replacement_notes",
        "description", "remarks",
    ]:
        val = getattr(payload, field)
        if val is not None:
            setattr(asset, field, val.strip() if isinstance(val, str) else val)

    check_single_asset_warranty_notification(db, asset)
    log_audit(
        db,
        user=current_user,
        action="ASSET_UPDATED",
        entity_type="ASSET",
        entity_id=asset.asset_id,
        summary=f"Asset metadata updated | {asset.location.name}",
        details={"location": asset.location.name},
    )
    db.commit()
    ws_manager.broadcast_sync("ASSET_UPDATED", {"asset_id": asset.asset_id})
    return asset_to_out(_lookup_asset(db, asset.asset_id), alert_days=get_warranty_alert_days(db))


@router.put("/{asset_ref}/warranty", response_model=AssetOut)
def update_asset_warranty(
    asset_ref: str,
    payload: WarrantyUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "STORE_KEEPER")),
):
    asset = _lookup_asset(db, asset_ref)
    for field in [
        "warranty_start", "warranty_end", "warranty_provider", "warranty_type",
        "warranty_coverage", "warranty_contact", "warranty_claim_number", "warranty_terms",
    ]:
        val = getattr(payload, field)
        if val is not None:
            setattr(asset, field, val.strip() if isinstance(val, str) else val)

    check_single_asset_warranty_notification(db, asset)
    log_audit(
        db,
        user=current_user,
        action="WARRANTY_UPDATED",
        entity_type="ASSET",
        entity_id=asset.asset_id,
        summary=f"Warranty details updated | {asset.asset_id}",
        details={"warranty_end": asset.warranty_end.isoformat() if asset.warranty_end else None},
    )
    db.commit()
    ws_manager.broadcast_sync("ASSET_UPDATED", {"asset_id": asset.asset_id})
    return asset_to_out(_lookup_asset(db, asset.asset_id), alert_days=get_warranty_alert_days(db))


@router.post("/{asset_ref}/warranty-contract", response_model=AssetOut)
def upload_warranty_contract(
    asset_ref: str,
    contract: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "STORE_KEEPER")),
):
    asset = _lookup_asset(db, asset_ref)
    url, mime, size = _save_upload(contract, ALLOWED_DOC_EXTS, "warranties")
    asset.warranty_contract_path = url
    db.add(
        Attachment(
            entity_type="WARRANTY_CONTRACT",
            entity_id=asset.id,
            file_name=contract.filename or "warranty_contract",
            stored_path=url,
            mime_type=mime,
            file_size=size,
            uploaded_by=current_user.id,
        )
    )
    log_audit(db, user=current_user, action="WARRANTY_CONTRACT_UPLOADED", entity_type="ASSET", entity_id=asset.asset_id, summary=f"Warranty contract uploaded | {asset.asset_id}")
    db.commit()
    return asset_to_out(_lookup_asset(db, asset.asset_id), alert_days=get_warranty_alert_days(db))


@router.post("/{asset_ref}/status", response_model=AssetOut)
def update_asset_status(
    asset_ref: str,
    payload: AssetStatusChange,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "TECHNICIAN", "STORE_KEEPER")),
):
    asset = _lookup_asset(db, asset_ref)
    prev_status = asset.status

    # Role-specific guardrails
    role = current_user.role.name.upper()
    if role == "TECHNICIAN" and payload.new_status == "RETIRED" and asset.status != "UNDER_REPAIR":
        raise HTTPException(status_code=403, detail="Technicians can retire assets only after repair assessment (UNDER_REPAIR)")

    if payload.location_id:
        loc = db.query(Location).filter(Location.id == payload.location_id).first()
        if not loc:
            raise HTTPException(status_code=400, detail="Target location not found")
        asset.location_id = loc.id

    if payload.assigned_to_name is not None:
        asset.assigned_to_name = payload.assigned_to_name or None

    change_asset_status(db, asset, payload.new_status, current_user, payload.remarks)

    if payload.new_status == "RETIRED":
        asset.retirement_date = asset.retirement_date or date.today()
        asset.retirement_reason = asset.retirement_reason or payload.remarks
        asset.retirement_approved_by = current_user.id
        create_service_event_record(
            db,
            asset=asset,
            user=current_user,
            event_type="DISPOSAL",
            title="Asset Retired Lifecycle Record",
            description=payload.remarks,
            work_result="COMPLETED",
            status_before=prev_status,
            status_after="RETIRED",
        )

    loc_name = asset.location.name if asset.location else "CMRL"
    log_audit(
        db,
        user=current_user,
        action="STATUS_CHANGED",
        entity_type="ASSET",
        entity_id=asset.asset_id,
        summary=f"Status {payload.new_status} | {loc_name}",
        details={"location": loc_name, "new_status": payload.new_status, "remarks": payload.remarks},
    )
    db.commit()
    ws_manager.broadcast_sync("ASSET_STATUS_CHANGED", {"asset_id": asset.asset_id, "status": payload.new_status})
    return asset_to_out(_lookup_asset(db, asset.asset_id), alert_days=get_warranty_alert_days(db))


@router.get("/{asset_ref}/qr")
def get_asset_qr_png(
    asset_ref: str,
    label: bool = Query(default=True),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    asset = _lookup_asset(db, asset_ref)
    cat_code = asset.category.code if asset.category else "IT"
    png_bytes = generate_qr_bytes(asset.asset_id, category_code=cat_code, include_label=label)
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Content-Disposition": f'inline; filename="{asset.asset_id}-qr.png"'},
    )


@router.delete("/{asset_ref}", status_code=status.HTTP_200_OK)
def archive_asset(
    asset_ref: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN")),
):
    asset = _lookup_asset(db, asset_ref)
    asset.is_archived = True
    log_audit(
        db,
        user=current_user,
        action="ASSET_ARCHIVED",
        entity_type="ASSET",
        entity_id=asset.asset_id,
        summary=f"Asset archived | {asset.location.name}",
        details={"location": asset.location.name},
    )
    db.commit()
    ws_manager.broadcast_sync("ASSET_ARCHIVED", {"asset_id": asset.asset_id})
    return {"message": f"Asset {asset.asset_id} archived successfully"}
