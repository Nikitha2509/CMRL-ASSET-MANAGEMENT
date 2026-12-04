import math
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user, require_roles
from app.core.ws import ws_manager
from app.models.asset import Asset, Attachment
from app.models.core import User
from app.models.operations import MaintenanceTicket
from app.models.service_history import ServiceEvent
from app.schemas.service_history import (
    ServiceEventCreate,
    ServiceEventOut,
    ServiceEventUpdate,
    ServiceHistoryListResponse,
)
from app.services.export_service import export_csv_bytes, export_excel_bytes, export_pdf_bytes
from app.services.lifecycle import log_audit
from app.services.service_history import (
    compute_downtime_minutes,
    create_service_event_record,
    service_event_to_out,
)

router = APIRouter(prefix="/api/service-history", tags=["Service History"])

ALLOWED_SERVICE_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".txt", ".csv"}


def _resolve_asset(db: Session, ref: str | int) -> Asset:
    q = db.query(Asset).options(joinedload(Asset.category), joinedload(Asset.location))
    if isinstance(ref, int) or (isinstance(ref, str) and ref.isdigit()):
        asset = q.filter(Asset.id == int(ref)).first()
    else:
        asset = q.filter(Asset.asset_id == str(ref).strip().upper()).first()
    if not asset:
        raise HTTPException(status_code=404, detail=f"Asset '{ref}' not found")
    return asset


def _base_service_query(db: Session):
    return db.query(ServiceEvent).options(
        joinedload(ServiceEvent.asset).joinedload(Asset.category),
        joinedload(ServiceEvent.asset).joinedload(Asset.location),
        joinedload(ServiceEvent.ticket),
        joinedload(ServiceEvent.technician),
        joinedload(ServiceEvent.vendor),
        joinedload(ServiceEvent.creator),
        joinedload(ServiceEvent.parts_used),
    )


def _apply_filters(
    q,
    db: Session,
    asset_ref: str | None = None,
    event_type: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    technician_id: int | None = None,
    vendor_id: int | None = None,
    status_filter: str | None = None,
    work_result: str | None = None,
    ticket_id: int | None = None,
    overdue_only: bool = False,
    include_archived: bool = False,
    search: str | None = None,
):
    if not include_archived:
        q = q.filter(ServiceEvent.is_archived.is_(False))
    if asset_ref:
        asset = _resolve_asset(db, asset_ref)
        q = q.filter(ServiceEvent.asset_id == asset.id)
    if event_type:
        q = q.filter(ServiceEvent.event_type == event_type)
    if date_from:
        q = q.filter(ServiceEvent.event_timestamp >= datetime.combine(date_from, datetime.min.time(), tzinfo=timezone.utc))
    if date_to:
        q = q.filter(ServiceEvent.event_timestamp <= datetime.combine(date_to, datetime.max.time(), tzinfo=timezone.utc))
    if technician_id:
        q = q.filter(ServiceEvent.technician_id == technician_id)
    if vendor_id:
        q = q.filter(ServiceEvent.vendor_id == vendor_id)
    if status_filter:
        q = q.filter(ServiceEvent.status_after == status_filter)
    if work_result:
        q = q.filter(ServiceEvent.work_result == work_result)
    if ticket_id:
        q = q.filter(ServiceEvent.ticket_id == ticket_id)
    if overdue_only:
        q = q.filter(ServiceEvent.next_service_date.is_not(None), ServiceEvent.next_service_date < date.today())
    if search:
        term = f"%{search.strip()}%"
        q = q.join(ServiceEvent.asset).filter(
            or_(
                ServiceEvent.service_number.ilike(term),
                ServiceEvent.title.ilike(term),
                ServiceEvent.description.ilike(term),
                ServiceEvent.findings.ilike(term),
                ServiceEvent.actions_performed.ilike(term),
                Asset.asset_id.ilike(term),
                Asset.name.ilike(term),
            )
        )
    return q


@router.get("", response_model=ServiceHistoryListResponse)
def list_service_history(
    asset_ref: str | None = Query(default=None, alias="asset"),
    event_type: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    technician_id: int | None = Query(default=None),
    vendor_id: int | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    work_result: str | None = Query(default=None),
    ticket_id: int | None = Query(default=None),
    overdue_only: bool = Query(default=False),
    include_archived: bool = Query(default=False),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    q = _apply_filters(
        _base_service_query(db),
        db,
        asset_ref=asset_ref,
        event_type=event_type,
        date_from=date_from,
        date_to=date_to,
        technician_id=technician_id,
        vendor_id=vendor_id,
        status_filter=status_filter,
        work_result=work_result,
        ticket_id=ticket_id,
        overdue_only=overdue_only,
        include_archived=include_archived,
        search=search,
    )
    all_matching = q.order_by(ServiceEvent.event_timestamp.desc()).all()
    total = len(all_matching)
    total_pages = max(1, math.ceil(total / page_size))
    paged = all_matching[(page - 1) * page_size : page * page_size]

    today = date.today()
    total_cost = round(sum(float(e.total_cost or 0) for e in all_matching), 2)
    total_downtime_hours = round(sum(int(e.downtime_minutes or 0) for e in all_matching) / 60.0, 2)
    overdue_count = sum(1 for e in all_matching if e.next_service_date and e.next_service_date < today and not e.is_archived)
    upcoming_count = sum(
        1 for e in all_matching if e.next_service_date and today <= e.next_service_date <= date.fromordinal(today.toordinal() + 30)
    )

    return ServiceHistoryListResponse(
        items=[ServiceEventOut(**service_event_to_out(db, e)) for e in paged],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        summary={
            "total_events": total,
            "total_cost": total_cost,
            "total_downtime_hours": total_downtime_hours,
            "overdue_inspections": overdue_count,
            "upcoming_30d": upcoming_count,
        },
    )


@router.get("/export")
def export_service_history(
    format: str = Query(default="csv", pattern=r"^(csv|xlsx|pdf)$"),
    asset_ref: str | None = Query(default=None, alias="asset"),
    event_type: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    technician_id: int | None = Query(default=None),
    vendor_id: int | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    q = _apply_filters(
        _base_service_query(db),
        db,
        asset_ref=asset_ref,
        event_type=event_type,
        date_from=date_from,
        date_to=date_to,
        technician_id=technician_id,
        vendor_id=vendor_id,
        status_filter=status_filter,
    )
    events = q.order_by(ServiceEvent.event_timestamp.desc()).all()
    headers = [
        "Service No", "Asset ID", "Asset Name", "Event Type", "Title",
        "Timestamp", "Technician / Provider", "Result", "Labor (INR)", "Parts (INR)",
        "Total Cost (INR)", "Downtime (min)", "Next Service",
    ]
    rows = [
        [
            e.service_number,
            e.asset.asset_id if e.asset else "",
            e.asset.name if e.asset else "",
            e.event_type,
            e.title,
            e.event_timestamp.strftime("%Y-%m-%d %H:%M"),
            (e.technician.full_name if e.technician else None) or e.service_provider or (e.vendor.name if e.vendor else "—"),
            e.work_result,
            str(e.labor_cost),
            str(e.parts_cost),
            str(e.total_cost),
            e.downtime_minutes,
            e.next_service_date.isoformat() if e.next_service_date else "—",
        ]
        for e in events
    ]
    if format == "xlsx":
        return Response(
            content=export_excel_bytes("Asset Service History", headers, rows),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="cmrl_service_history.xlsx"'},
        )
    if format == "pdf":
        return Response(
            content=export_pdf_bytes("Asset Service History", headers, rows),
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="cmrl_service_history.pdf"'},
        )
    return Response(
        content=export_csv_bytes(headers, rows),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="cmrl_service_history.csv"'},
    )


@router.get("/assets/{asset_ref}")
def get_asset_service_history(
    asset_ref: str,
    include_archived: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    asset = _resolve_asset(db, asset_ref)
    q = _base_service_query(db).filter(ServiceEvent.asset_id == asset.id)
    if not include_archived:
        q = q.filter(ServiceEvent.is_archived.is_(False))
    events = q.order_by(ServiceEvent.event_timestamp.desc()).all()

    today = date.today()
    next_dates = sorted([e.next_service_date for e in events if e.next_service_date is not None and not e.is_archived])
    next_scheduled = next_dates[0] if next_dates else None
    overdue_inspections = [e.service_number for e in events if e.next_service_date and e.next_service_date < today and not e.is_archived]

    return {
        "asset_id": asset.asset_id,
        "asset_name": asset.name,
        "items": [ServiceEventOut(**service_event_to_out(db, e)) for e in events],
        "summary": {
            "total_events": len(events),
            "total_labor_cost": round(sum(float(e.labor_cost or 0) for e in events), 2),
            "total_parts_cost": round(sum(float(e.parts_cost or 0) for e in events), 2),
            "total_service_cost": round(sum(float(e.total_cost or 0) for e in events), 2),
            "total_downtime_minutes": sum(int(e.downtime_minutes or 0) for e in events),
            "next_scheduled_service": next_scheduled.isoformat() if next_scheduled else None,
            "is_overdue": bool(next_scheduled and next_scheduled < today),
            "overdue_count": len(overdue_inspections),
        },
    }


@router.post("", response_model=ServiceEventOut, status_code=status.HTTP_201_CREATED)
def create_service_event(
    payload: ServiceEventCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "TECHNICIAN", "STORE_KEEPER")),
):
    asset = _resolve_asset(db, payload.asset_code_or_id)
    if payload.ticket_id:
        tkt = db.query(MaintenanceTicket).filter(MaintenanceTicket.id == payload.ticket_id).first()
        if not tkt:
            raise HTTPException(status_code=404, detail="Referenced maintenance ticket not found")

    ev = create_service_event_record(
        db,
        asset=asset,
        user=current_user,
        event_type=payload.event_type,
        title=payload.title,
        description=payload.description,
        findings=payload.findings,
        actions_performed=payload.actions_performed,
        next_service_date=payload.next_service_date,
        work_result=payload.work_result,
        ticket_id=payload.ticket_id,
        technician_id=payload.technician_id,
        vendor_id=payload.vendor_id,
        service_provider=payload.service_provider,
        labor_cost=payload.labor_cost,
        parts_cost=payload.parts_cost,
        downtime_start=payload.downtime_start,
        downtime_end=payload.downtime_end,
        downtime_minutes=payload.downtime_minutes,
        status_before=payload.status_before,
        status_after=payload.status_after,
        parts_summary=payload.parts_summary,
        parts_used=[p.model_dump() for p in payload.parts_used],
        warranty_claim_number=payload.warranty_claim_number,
        is_unplanned=payload.is_unplanned,
        event_timestamp=payload.event_timestamp,
    )
    db.commit()
    ws_manager.broadcast_sync("SERVICE_EVENT_CREATED", {"service_number": ev.service_number, "asset_id": asset.asset_id})
    loaded = _base_service_query(db).filter(ServiceEvent.id == ev.id).first()
    return ServiceEventOut(**service_event_to_out(db, loaded))


@router.put("/{event_id}", response_model=ServiceEventOut)
def update_service_event(
    event_id: int,
    payload: ServiceEventUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "TECHNICIAN", "STORE_KEEPER")),
):
    ev = _base_service_query(db).filter(ServiceEvent.id == event_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Service event not found")

    for field in [
        "event_type", "event_timestamp", "title", "description", "findings",
        "actions_performed", "next_service_date", "work_result", "technician_id",
        "vendor_id", "service_provider", "labor_cost", "parts_cost",
        "downtime_start", "downtime_end", "status_before", "status_after",
        "parts_summary", "warranty_claim_number", "is_unplanned",
    ]:
        val = getattr(payload, field)
        if val is not None:
            setattr(ev, field, val.strip() if isinstance(val, str) else val)

    if payload.downtime_minutes is not None or payload.downtime_start is not None or payload.downtime_end is not None:
        ev.downtime_minutes = compute_downtime_minutes(ev.downtime_start, ev.downtime_end, payload.downtime_minutes)

    ev.total_cost = (Decimal(str(ev.labor_cost or 0)) + Decimal(str(ev.parts_cost or 0))).quantize(Decimal("0.01"))
    ev.updated_by = current_user.id

    log_audit(
        db,
        user=current_user,
        action="SERVICE_EVENT_UPDATED",
        entity_type="SERVICE_EVENT",
        entity_id=ev.service_number,
        summary=f"Updated service event {ev.service_number} ({ev.asset.asset_id})",
    )
    db.commit()
    ws_manager.broadcast_sync("SERVICE_EVENT_UPDATED", {"service_number": ev.service_number})
    loaded = _base_service_query(db).filter(ServiceEvent.id == ev.id).first()
    return ServiceEventOut(**service_event_to_out(db, loaded))


@router.post("/{event_id}/attachments", response_model=ServiceEventOut)
def upload_service_attachment(
    event_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "TECHNICIAN", "STORE_KEEPER")),
):
    ev = _base_service_query(db).filter(ServiceEvent.id == event_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Service event not found")

    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_SERVICE_EXTS:
        raise HTTPException(status_code=400, detail=f"Unsupported file type '{ext}'")
    content = file.file.read()
    if len(content) > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"File exceeds {settings.MAX_UPLOAD_SIZE_MB} MB limit")

    folder = settings.upload_path / "service_events"
    folder.mkdir(parents=True, exist_ok=True)
    safe_name = f"{uuid4().hex}{ext}"
    (folder / safe_name).write_bytes(content)
    url = f"/static/uploads/service_events/{safe_name}"

    db.add(
        Attachment(
            entity_type="SERVICE_EVENT",
            entity_id=ev.id,
            file_name=file.filename or "attachment",
            stored_path=url,
            mime_type=file.content_type or "application/octet-stream",
            file_size=len(content),
            uploaded_by=current_user.id,
        )
    )
    log_audit(
        db,
        user=current_user,
        action="SERVICE_ATTACHMENT_UPLOADED",
        entity_type="SERVICE_EVENT",
        entity_id=ev.service_number,
        summary=f"Uploaded attachment '{file.filename}' to {ev.service_number}",
    )
    db.commit()
    loaded = _base_service_query(db).filter(ServiceEvent.id == ev.id).first()
    return ServiceEventOut(**service_event_to_out(db, loaded))


@router.delete("/{event_id}")
def archive_service_event(
    event_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN")),
):
    ev = _base_service_query(db).filter(ServiceEvent.id == event_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Service event not found")
    ev.is_archived = True
    ev.updated_by = current_user.id
    log_audit(
        db,
        user=current_user,
        action="SERVICE_EVENT_ARCHIVED",
        entity_type="SERVICE_EVENT",
        entity_id=ev.service_number,
        summary=f"Archived service event {ev.service_number}",
    )
    db.commit()
    return {"message": f"Service event {ev.service_number} archived"}
