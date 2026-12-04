from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.models.asset import Asset, Attachment
from app.models.core import User
from app.models.service_history import ServiceEvent, ServiceEventPart
from app.models.spare_parts import SparePart
from app.services.id_generator import generate_service_number
from app.services.lifecycle import create_notification, get_setting_float, log_audit
from app.services.spare_parts import apply_spare_stock_operation


def compute_downtime_minutes(
    downtime_start: datetime | None,
    downtime_end: datetime | None,
    explicit_minutes: int | None = None,
) -> int:
    if explicit_minutes is not None:
        return max(0, int(explicit_minutes))
    if downtime_start and downtime_end:
        s = downtime_start.replace(tzinfo=timezone.utc) if downtime_start.tzinfo is None else downtime_start
        e = downtime_end.replace(tzinfo=timezone.utc) if downtime_end.tzinfo is None else downtime_end
        return max(0, int((e - s).total_seconds() // 60))
    return 0


def create_service_event_record(
    db: Session,
    asset: Asset,
    user: User,
    event_type: str,
    title: str,
    description: str | None = None,
    findings: str | None = None,
    actions_performed: str | None = None,
    next_service_date: date | None = None,
    work_result: str = "COMPLETED",
    ticket_id: int | None = None,
    technician_id: int | None = None,
    vendor_id: int | None = None,
    service_provider: str | None = None,
    labor_cost: Decimal = Decimal("0.00"),
    parts_cost: Decimal = Decimal("0.00"),
    downtime_start: datetime | None = None,
    downtime_end: datetime | None = None,
    downtime_minutes: int | None = None,
    status_before: str | None = None,
    status_after: str | None = None,
    parts_summary: str | None = None,
    parts_used: list[dict[str, Any]] | None = None,
    warranty_claim_number: str | None = None,
    is_unplanned: bool = False,
    event_timestamp: datetime | None = None,
) -> ServiceEvent:
    srv_num = generate_service_number(db)
    dt_mins = compute_downtime_minutes(downtime_start, downtime_end, downtime_minutes)

    ev = ServiceEvent(
        service_number=srv_num,
        asset_id=asset.id,
        ticket_id=ticket_id,
        event_type=event_type,
        event_timestamp=event_timestamp or datetime.now(timezone.utc),
        title=title.strip()[:200],
        description=description,
        findings=findings,
        actions_performed=actions_performed,
        next_service_date=next_service_date,
        work_result=work_result,
        technician_id=technician_id or user.id,
        vendor_id=vendor_id,
        service_provider=service_provider,
        labor_cost=Decimal(str(labor_cost or 0)).quantize(Decimal("0.01")),
        parts_cost=Decimal(str(parts_cost or 0)).quantize(Decimal("0.01")),
        total_cost=Decimal("0.00"),
        downtime_start=downtime_start,
        downtime_end=downtime_end,
        downtime_minutes=dt_mins,
        status_before=status_before or asset.status,
        status_after=status_after or asset.status,
        parts_summary=parts_summary,
        warranty_claim_number=warranty_claim_number,
        is_unplanned=is_unplanned,
        created_by=user.id,
        updated_by=user.id,
    )
    db.add(ev)
    db.flush()

    computed_parts_cost = Decimal("0.00")
    part_labels: list[str] = []
    for item in parts_used or []:
        qty = int(item.get("quantity", 1))
        sp_id = item.get("spare_part_id")
        part_name = item.get("part_name", "")
        part_number = item.get("part_number")
        unit_cost = Decimal(str(item.get("unit_cost", 0)))
        txn_id = None

        if sp_id:
            sp = db.query(SparePart).filter(SparePart.id == sp_id).first()
            if sp:
                part_name = part_name or sp.name
                part_number = part_number or sp.part_number
                if unit_cost == 0:
                    unit_cost = Decimal(str(sp.unit_cost or 0))
                if item.get("deduct_stock", True):
                    txn = apply_spare_stock_operation(
                        db,
                        part=sp,
                        transaction_type="ISSUE",
                        quantity=qty,
                        user=user,
                        unit_cost=unit_cost,
                        ticket_id=ticket_id,
                        asset_id=asset.id,
                        reference_no=srv_num,
                        remarks=f"Issued for service {srv_num} ({asset.asset_id})",
                    )
                    txn_id = txn.id

        line_total = (Decimal(qty) * unit_cost).quantize(Decimal("0.01"))
        computed_parts_cost += line_total
        part_labels.append(f"{part_name} x{qty}")
        db.add(
            ServiceEventPart(
                service_event_id=ev.id,
                spare_part_id=sp_id,
                part_name=part_name,
                part_number=part_number,
                quantity=qty,
                unit_cost=unit_cost,
                total_cost=line_total,
                stock_transaction_id=txn_id,
            )
        )

    if parts_used:
        ev.parts_cost = computed_parts_cost
        if not ev.parts_summary:
            ev.parts_summary = ", ".join(part_labels)

    ev.total_cost = (ev.labor_cost + ev.parts_cost).quantize(Decimal("0.01"))

    # High-cost maintenance alert
    high_cost_thresh = Decimal(str(get_setting_float(db, "high_cost_maintenance_alert_inr", 25000.0)))
    if ev.total_cost >= high_cost_thresh and high_cost_thresh > 0:
        create_notification(
            db,
            title=f"High-Cost Service Alert: {asset.asset_id}",
            message=f"Service event {srv_num} ({ev.event_type}) recorded total cost INR {ev.total_cost}.",
            notification_type="HIGH_COST_MAINTENANCE",
            severity="WARNING",
            entity_type="ASSET",
            entity_id=asset.asset_id,
            target_role="ADMIN",
            dedup_key=f"HIGH_COST_SRV:{srv_num}",
        )

    log_audit(
        db,
        user=user,
        action="SERVICE_EVENT_RECORDED",
        entity_type="ASSET",
        entity_id=asset.asset_id,
        summary=f"{ev.event_type}: {ev.title} | INR {ev.total_cost}",
        details={"service_number": srv_num, "event_type": ev.event_type, "total_cost": float(ev.total_cost)},
    )
    return ev


def service_event_to_out(db: Session, ev: ServiceEvent) -> dict[str, Any]:
    today = date.today()
    attachments = (
        db.query(Attachment)
        .filter(Attachment.entity_type == "SERVICE_EVENT", Attachment.entity_id == ev.id)
        .order_by(Attachment.created_at.desc())
        .all()
    )
    is_overdue = bool(
        ev.next_service_date is not None
        and ev.next_service_date < today
        and not ev.is_archived
        and ev.asset
        and ev.asset.status != "RETIRED"
    )
    return {
        "id": ev.id,
        "service_number": ev.service_number,
        "asset_db_id": ev.asset_id,
        "asset_id": ev.asset.asset_id if ev.asset else "",
        "asset_name": ev.asset.name if ev.asset else "",
        "asset_category": ev.asset.category.name if ev.asset and ev.asset.category else "",
        "location_name": ev.asset.location.name if ev.asset and ev.asset.location else "",
        "ticket_id": ev.ticket_id,
        "ticket_number": ev.ticket.ticket_number if ev.ticket else None,
        "event_type": ev.event_type,
        "event_timestamp": ev.event_timestamp,
        "title": ev.title,
        "description": ev.description,
        "findings": ev.findings,
        "actions_performed": ev.actions_performed,
        "next_service_date": ev.next_service_date,
        "is_next_service_overdue": is_overdue,
        "work_result": ev.work_result,
        "technician_id": ev.technician_id,
        "technician_name": ev.technician.full_name if ev.technician else None,
        "vendor_id": ev.vendor_id,
        "vendor_name": ev.vendor.name if ev.vendor else None,
        "service_provider": ev.service_provider,
        "labor_cost": ev.labor_cost,
        "parts_cost": ev.parts_cost,
        "total_cost": ev.total_cost,
        "downtime_start": ev.downtime_start,
        "downtime_end": ev.downtime_end,
        "downtime_minutes": ev.downtime_minutes,
        "status_before": ev.status_before,
        "status_after": ev.status_after,
        "parts_summary": ev.parts_summary,
        "parts_used": [
            {
                "id": p.id,
                "spare_part_id": p.spare_part_id,
                "part_name": p.part_name,
                "part_number": p.part_number,
                "quantity": p.quantity,
                "unit_cost": p.unit_cost,
                "total_cost": p.total_cost,
                "stock_transaction_id": p.stock_transaction_id,
            }
            for p in (ev.parts_used or [])
        ],
        "warranty_claim_number": ev.warranty_claim_number,
        "is_unplanned": ev.is_unplanned,
        "is_archived": ev.is_archived,
        "attachments": [
            {
                "id": a.id,
                "file_name": a.file_name,
                "url": a.stored_path,
                "mime_type": a.mime_type,
                "file_size": a.file_size,
                "created_at": a.created_at,
            }
            for a in attachments
        ],
        "created_by": ev.created_by,
        "created_by_name": ev.creator.full_name if ev.creator else "System",
        "created_at": ev.created_at,
        "updated_at": ev.updated_at,
    }
