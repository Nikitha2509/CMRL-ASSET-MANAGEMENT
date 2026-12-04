from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.asset import Asset, AssetCategory
from app.models.budget import BudgetPlan
from app.models.core import Location, User
from app.models.operations import AssetMovement, MaintenanceTicket
from app.models.service_history import ServiceEvent
from app.models.spare_parts import SparePart, SpareStockTransaction
from app.schemas.dashboard import AnalyticsResponse
from app.services.budget import compute_budget_actuals_and_forecast
from app.services.export_service import export_csv_bytes, export_excel_bytes, export_pdf_bytes
from app.services.replacement import analyze_asset_replacement, get_replacement_rules
from app.services.warranty import compute_warranty_state, get_warranty_alert_days

router = APIRouter(prefix="/api/reports", tags=["Reports & Analytics"])

REPORT_DEFINITIONS = {
    "asset_register": "Total Asset Register (Nandanam HQ)",
    "asset_status": "Asset Status Report",
    "station_wise": "Floor / Zone-wise Asset Report (Nandanam HQ)",
    "category_wise": "Category-wise Asset Report",
    "fault_maintenance": "Fault and Maintenance Report",
    "asset_movement": "Asset Movement Report",
    "warranty_expiry": "Warranty Expiry & Renewal Report",
    "spare_inventory": "Spare Store Asset Buffer Report",
    "retired_assets": "Retired Asset Report",
    "service_history": "Asset Service History Report",
    "inspection_schedules": "Scheduled & Overdue Inspections Report",
    "lifecycle_disposal": "Asset Lifecycle & Disposal Report",
    "spare_parts_inventory": "Spare Parts Stock & Valuation Report",
    "spare_parts_usage": "Spare Parts Usage & Transactions Report",
    "maintenance_cost": "Maintenance Cost Breakdown Report",
    "budget_forecast": "Budget Forecast & Variance Report",
    "replacement_candidates": "Replacement Candidates & Priority Report",
    "expenditure_summary": "Purchase, Maintenance & Replacement Expenditure Report",
    "maintenance_downtime": "Maintenance Downtime Analysis Report",
}


def _build_report_dataset(
    db: Session,
    report_type: str,
    location_id: int | None = None,
    category_id: int | None = None,
    department_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> tuple[str, list[str], list[list[Any]]]:
    if report_type not in REPORT_DEFINITIONS:
        raise HTTPException(status_code=400, detail=f"Unknown report type '{report_type}'")

    title = REPORT_DEFINITIONS[report_type]
    today = date.today()
    alert_days = get_warranty_alert_days(db)

    assets_q = db.query(Asset).options(
        joinedload(Asset.category),
        joinedload(Asset.location),
        joinedload(Asset.department),
        joinedload(Asset.vendor),
    ).filter(Asset.is_archived.is_(False))
    if location_id:
        assets_q = assets_q.filter(Asset.location_id == location_id)
    if category_id:
        assets_q = assets_q.filter(Asset.category_id == category_id)
    if department_id:
        assets_q = assets_q.filter(Asset.department_id == department_id)
    if date_from:
        assets_q = assets_q.filter(Asset.created_at >= datetime.combine(date_from, datetime.min.time(), tzinfo=timezone.utc))
    if date_to:
        assets_q = assets_q.filter(Asset.created_at <= datetime.combine(date_to, datetime.max.time(), tzinfo=timezone.utc))
    assets = assets_q.order_by(Asset.asset_id.asc()).all()
    asset_id_set = {a.id for a in assets}

    if report_type == "asset_register":
        headers = ["Asset ID", "Name", "Category", "Manufacturer", "Model", "Serial No", "Location", "Assigned To", "Status", "Warranty End"]
        rows = [
            [
                a.asset_id, a.name, a.category.name if a.category else "", a.manufacturer, a.model,
                a.serial_number, a.location.name if a.location else "", a.assigned_to_name or "-",
                a.status, a.warranty_end.isoformat() if a.warranty_end else "-",
            ]
            for a in assets
        ]
        return title, headers, rows

    if report_type == "asset_status":
        headers = ["Status", "Asset Count", "Percentage", "Asset IDs (Sample)"]
        total = max(len(assets), 1)
        by_status: dict[str, list[Asset]] = {}
        for a in assets:
            by_status.setdefault(a.status, []).append(a)
        rows = [
            [st, len(items), f"{round(len(items) * 100 / total, 1)}%", ", ".join(x.asset_id for x in items[:5])]
            for st, items in sorted(by_status.items())
        ]
        return title, headers, rows

    if report_type == "station_wise":
        headers = ["Zone Code", "Nandanam HQ Floor / Zone", "Facility Type", "Total", "Working", "Not Working", "Under Repair", "In Store"]
        locs = db.query(Location).filter(Location.is_active.is_(True)).order_by(Location.sequence_order.asc()).all()
        rows = []
        for l in locs:
            if location_id and l.id != location_id:
                continue
            la = [a for a in assets if a.location_id == l.id]
            rows.append([
                l.location_code, l.name, l.location_type.replace("_", " "), len(la),
                sum(1 for a in la if a.status == "WORKING"),
                sum(1 for a in la if a.status == "NOT_WORKING"),
                sum(1 for a in la if a.status == "UNDER_REPAIR"),
                sum(1 for a in la if a.status == "IN_STORE"),
            ])
        return title, headers, rows

    if report_type == "category_wise":
        headers = ["Category Code", "Category Name", "Total", "Working", "In Store", "Faulty / Repair", "Retired"]
        cats = db.query(AssetCategory).order_by(AssetCategory.name.asc()).all()
        rows = []
        for c in cats:
            if category_id and c.id != category_id:
                continue
            ca = [a for a in assets if a.category_id == c.id]
            rows.append([
                c.code, c.name, len(ca),
                sum(1 for a in ca if a.status == "WORKING"),
                sum(1 for a in ca if a.status == "IN_STORE"),
                sum(1 for a in ca if a.status in {"NOT_WORKING", "UNDER_REPAIR"}),
                sum(1 for a in ca if a.status == "RETIRED"),
            ])
        return title, headers, rows

    if report_type == "fault_maintenance":
        tq = db.query(MaintenanceTicket).options(
            joinedload(MaintenanceTicket.asset).joinedload(Asset.category),
            joinedload(MaintenanceTicket.location),
            joinedload(MaintenanceTicket.technician),
        )
        if location_id:
            tq = tq.filter(MaintenanceTicket.location_id == location_id)
        if date_from:
            tq = tq.filter(MaintenanceTicket.reported_at >= datetime.combine(date_from, datetime.min.time(), tzinfo=timezone.utc))
        if date_to:
            tq = tq.filter(MaintenanceTicket.reported_at <= datetime.combine(date_to, datetime.max.time(), tzinfo=timezone.utc))
        tickets = tq.order_by(MaintenanceTicket.reported_at.desc()).all()
        if category_id:
            tickets = [t for t in tickets if t.asset and t.asset.category_id == category_id]
        headers = ["Ticket No", "Asset ID", "Asset Name", "Location", "Fault Category", "Priority", "Status", "Technician", "Reported Date"]
        rows = [
            [
                t.ticket_number,
                t.asset.asset_id if t.asset else "",
                t.asset.name if t.asset else "",
                t.location.name if t.location else "",
                t.fault_category,
                t.priority,
                t.status,
                t.technician.full_name if t.technician else "Unassigned",
                t.reported_at.strftime("%Y-%m-%d %H:%M"),
            ]
            for t in tickets
        ]
        return title, headers, rows

    if report_type == "asset_movement":
        mq = db.query(AssetMovement).options(
            joinedload(AssetMovement.asset),
            joinedload(AssetMovement.from_location),
            joinedload(AssetMovement.to_location),
            joinedload(AssetMovement.requester),
        )
        if location_id:
            mq = mq.filter((AssetMovement.from_location_id == location_id) | (AssetMovement.to_location_id == location_id))
        if date_from:
            mq = mq.filter(AssetMovement.transfer_date >= date_from)
        if date_to:
            mq = mq.filter(AssetMovement.transfer_date <= date_to)
        movs = mq.order_by(AssetMovement.transfer_date.desc()).all()
        if category_id:
            movs = [m for m in movs if m.asset and m.asset.category_id == category_id]
        headers = ["Movement No", "Asset ID", "Asset Name", "From", "To", "Transfer Date", "Issued To", "Approval", "Reason"]
        rows = [
            [
                m.movement_number,
                m.asset.asset_id if m.asset else "",
                m.asset.name if m.asset else "",
                m.from_location.name if m.from_location else "",
                m.to_location.name if m.to_location else "",
                m.transfer_date.isoformat(),
                m.issued_to or "-",
                m.approval_status,
                m.reason,
            ]
            for m in movs
        ]
        return title, headers, rows

    if report_type == "warranty_expiry":
        headers = ["Asset ID", "Asset Name", "Category", "Location", "Provider", "Type", "Warranty End", "Days Remaining", "Warranty State"]
        rows = []
        for a in sorted([x for x in assets if x.warranty_end is not None], key=lambda x: x.warranty_end):
            state, days_left = compute_warranty_state(a, today=today, alert_days=alert_days)
            rows.append([
                a.asset_id, a.name, a.category.name if a.category else "",
                a.location.name if a.location else "",
                a.warranty_provider or (a.vendor.name if a.vendor else "-"),
                a.warranty_type or "-",
                a.warranty_end.isoformat(), days_left if days_left is not None else "-", state,
            ])
        return title, headers, rows

    if report_type == "spare_inventory":
        headers = ["Asset ID", "Asset Name", "Category", "Manufacturer", "Model", "Serial No", "Store Location", "Warranty End"]
        spares = [a for a in assets if a.status == "IN_STORE"]
        rows = [
            [
                a.asset_id, a.name, a.category.name if a.category else "",
                a.manufacturer, a.model, a.serial_number,
                a.location.name if a.location else "", a.warranty_end.isoformat() if a.warranty_end else "-",
            ]
            for a in spares
        ]
        return title, headers, rows

    if report_type == "service_history":
        sq = db.query(ServiceEvent).options(
            joinedload(ServiceEvent.asset).joinedload(Asset.category),
            joinedload(ServiceEvent.technician),
            joinedload(ServiceEvent.vendor),
        ).filter(ServiceEvent.is_archived.is_(False))
        if date_from:
            sq = sq.filter(ServiceEvent.event_timestamp >= datetime.combine(date_from, datetime.min.time(), tzinfo=timezone.utc))
        if date_to:
            sq = sq.filter(ServiceEvent.event_timestamp <= datetime.combine(date_to, datetime.max.time(), tzinfo=timezone.utc))
        events = [e for e in sq.order_by(ServiceEvent.event_timestamp.desc()).all() if (not location_id and not category_id and not department_id) or e.asset_id in asset_id_set]
        headers = ["Service No", "Asset ID", "Asset Name", "Event Type", "Title", "Timestamp", "Technician / Vendor", "Total Cost (INR)", "Downtime (min)", "Result"]
        rows = [
            [
                e.service_number, e.asset.asset_id if e.asset else "", e.asset.name if e.asset else "",
                e.event_type, e.title, e.event_timestamp.strftime("%Y-%m-%d %H:%M"),
                (e.technician.full_name if e.technician else None) or e.service_provider or (e.vendor.name if e.vendor else "-"),
                str(e.total_cost), e.downtime_minutes, e.work_result,
            ]
            for e in events
        ]
        return title, headers, rows

    if report_type == "inspection_schedules":
        events = db.query(ServiceEvent).options(joinedload(ServiceEvent.asset).joinedload(Asset.location), joinedload(ServiceEvent.technician)).filter(
            ServiceEvent.is_archived.is_(False), ServiceEvent.next_service_date.is_not(None)
        ).order_by(ServiceEvent.next_service_date.asc()).all()
        if location_id or category_id or department_id:
            events = [e for e in events if e.asset_id in asset_id_set]
        headers = ["Service No", "Asset ID", "Asset Name", "Location", "Last Event Type", "Next Service Date", "Days Until Due", "Schedule State", "Assigned Tech"]
        rows = []
        for e in events:
            days_until = (e.next_service_date - today).days
            st = "OVERDUE" if days_until < 0 else ("DUE_SOON" if days_until <= 14 else "SCHEDULED")
            rows.append([
                e.service_number, e.asset.asset_id if e.asset else "", e.asset.name if e.asset else "",
                e.asset.location.name if e.asset and e.asset.location else "",
                e.event_type, e.next_service_date.isoformat(), days_until, st,
                e.technician.full_name if e.technician else "-",
            ])
        return title, headers, rows

    if report_type == "lifecycle_disposal":
        headers = ["Asset ID", "Name", "Category", "Lifecycle Stage", "Status", "Location", "Department", "PO Ref", "Retired Date", "Disposal Method", "Disposition Ref"]
        rows = [
            [
                a.asset_id, a.name, a.category.name if a.category else "", a.lifecycle_stage, a.status,
                a.location.name if a.location else "", a.department.name if a.department else "-",
                a.purchase_order_ref or "-", a.retirement_date.isoformat() if a.retirement_date else "-",
                a.disposal_method or "-", a.final_disposition_ref or "-",
            ]
            for a in assets
        ]
        return title, headers, rows

    if report_type == "spare_parts_inventory":
        parts = db.query(SparePart).options(joinedload(SparePart.category), joinedload(SparePart.location)).filter(SparePart.is_active.is_(True)).order_by(SparePart.sku.asc()).all()
        if location_id:
            parts = [p for p in parts if p.location_id == location_id]
        headers = ["SKU", "Name", "Category", "Part No", "On Hand", "Reserved", "Available", "Min Stock", "Unit Cost (INR)", "Valuation (INR)"]
        rows = [
            [
                p.sku, p.name, p.category.name if p.category else "", p.part_number,
                p.quantity_on_hand, p.reserved_quantity, p.available_quantity, p.minimum_stock,
                str(p.unit_cost), str(round(p.quantity_on_hand * float(p.unit_cost or 0), 2)),
            ]
            for p in parts
        ]
        return title, headers, rows

    if report_type == "spare_parts_usage":
        txq = db.query(SpareStockTransaction).options(
            joinedload(SpareStockTransaction.spare_part),
            joinedload(SpareStockTransaction.asset),
            joinedload(SpareStockTransaction.ticket),
            joinedload(SpareStockTransaction.performer),
        )
        if date_from:
            txq = txq.filter(SpareStockTransaction.created_at >= datetime.combine(date_from, datetime.min.time(), tzinfo=timezone.utc))
        if date_to:
            txq = txq.filter(SpareStockTransaction.created_at <= datetime.combine(date_to, datetime.max.time(), tzinfo=timezone.utc))
        txns = txq.order_by(SpareStockTransaction.created_at.desc()).all()
        headers = ["Txn No", "SKU", "Part Name", "Type", "Qty", "Total Cost (INR)", "Asset ID", "Ticket", "Actor", "Date"]
        rows = [
            [
                t.transaction_number, t.spare_part.sku if t.spare_part else "", t.spare_part.name if t.spare_part else "",
                t.transaction_type, t.quantity, str(t.total_cost),
                t.asset.asset_id if t.asset else "-", t.ticket.ticket_number if t.ticket else "-",
                t.performer.full_name if t.performer else "System", t.created_at.strftime("%Y-%m-%d %H:%M"),
            ]
            for t in txns
        ]
        return title, headers, rows

    if report_type == "maintenance_cost":
        events = db.query(ServiceEvent).options(joinedload(ServiceEvent.asset).joinedload(Asset.category)).filter(ServiceEvent.is_archived.is_(False)).all()
        if location_id or category_id or department_id:
            events = [e for e in events if e.asset_id in asset_id_set]
        by_asset: dict[int, dict[str, Any]] = {}
        for e in events:
            if not e.asset:
                continue
            row = by_asset.setdefault(e.asset_id, {
                "asset_id": e.asset.asset_id, "name": e.asset.name,
                "cat": e.asset.category.name if e.asset.category else "",
                "count": 0, "labor": 0.0, "parts": 0.0, "total": 0.0,
            })
            row["count"] += 1
            row["labor"] += float(e.labor_cost or 0)
            row["parts"] += float(e.parts_cost or 0)
            row["total"] += float(e.total_cost or 0)
        headers = ["Asset ID", "Asset Name", "Category", "Service Count", "Labor Cost (INR)", "Parts Cost (INR)", "Total Maint Cost (INR)"]
        rows = [
            [r["asset_id"], r["name"], r["cat"], r["count"], round(r["labor"], 2), round(r["parts"], 2), round(r["total"], 2)]
            for r in sorted(by_asset.values(), key=lambda x: -x["total"])
        ]
        return title, headers, rows

    if report_type == "budget_forecast":
        bq = db.query(BudgetPlan).options(joinedload(BudgetPlan.department), joinedload(BudgetPlan.category))
        if department_id:
            bq = bq.filter(BudgetPlan.department_id == department_id)
        if category_id:
            bq = bq.filter(BudgetPlan.category_id == category_id)
        plans = bq.order_by(BudgetPlan.fiscal_year.desc()).all()
        headers = ["Budget Code", "Title", "FY", "Period", "Status", "Department", "Planned (INR)", "Actual (INR)", "Variance (INR)", "Utilization %"]
        rows = []
        for p in plans:
            m = compute_budget_actuals_and_forecast(db, p)
            rows.append([
                p.budget_code, p.title, p.fiscal_year, f"{p.period_type}{f' Q{p.quarter}' if p.quarter else ''}",
                p.status, p.department.name if p.department else "All",
                m["total_planned"], m["total_actual"], m["variance"], f"{m['utilization_pct']}%",
            ])
        return title, headers, rows

    if report_type == "replacement_candidates":
        rules = get_replacement_rules(db)
        all_events = db.query(ServiceEvent).filter(ServiceEvent.is_archived.is_(False)).all()
        ev_map: dict[int, list[ServiceEvent]] = {}
        for e in all_events:
            ev_map.setdefault(e.asset_id, []).append(e)
        analyses = [
            analyze_asset_replacement(a, ev_map.get(a.id, []), rules, alert_days, today=today)
            for a in assets if a.status != "RETIRED"
        ]
        analyses.sort(key=lambda r: (-r["priority_score"], -r["repair_vs_replacement_ratio_pct"]))
        headers = ["Asset ID", "Name", "Category", "Purchase (INR)", "Repl. Cost (INR)", "Maint (INR)", "Ratio %", "Rem Life (y)", "Priority", "Recommendation"]
        rows = [
            [
                r["asset_id"], r["name"], r["category_name"], r["purchase_cost"],
                r["current_replacement_cost"], r["accumulated_maintenance_cost"],
                f"{r['repair_vs_replacement_ratio_pct']}%", r["remaining_useful_life_years"],
                r["priority"], r["recommendation"],
            ]
            for r in analyses
        ]
        return title, headers, rows

    if report_type == "expenditure_summary":
        all_events = db.query(ServiceEvent).filter(ServiceEvent.is_archived.is_(False)).all()
        ev_map: dict[int, float] = {}
        for e in all_events:
            ev_map[e.asset_id] = ev_map.get(e.asset_id, 0.0) + float(e.total_cost or 0)
        by_cat: dict[str, dict[str, Any]] = {}
        for a in assets:
            cname = a.category.name if a.category else "Other"
            row = by_cat.setdefault(cname, {"count": 0, "purchase": 0.0, "maintenance": 0.0, "replacement": 0.0})
            row["count"] += 1
            row["purchase"] += float(a.purchase_cost or 0)
            row["maintenance"] += ev_map.get(a.id, 0.0)
            if a.replaced_by_asset_id or a.lifecycle_stage in {"RETIRED", "DISPOSED"}:
                row["replacement"] += float(a.replacement_cost_override or a.purchase_cost or 0)
        headers = ["Category", "Asset Count", "Purchase Spend (INR)", "Maintenance Spend (INR)", "Replacement / Retired Value (INR)", "Combined TCO (INR)"]
        rows = [
            [
                cname, r["count"], round(r["purchase"], 2), round(r["maintenance"], 2),
                round(r["replacement"], 2), round(r["purchase"] + r["maintenance"], 2),
            ]
            for cname, r in sorted(by_cat.items())
        ]
        return title, headers, rows

    if report_type == "maintenance_downtime":
        events = db.query(ServiceEvent).options(joinedload(ServiceEvent.asset).joinedload(Asset.category)).filter(ServiceEvent.is_archived.is_(False)).all()
        if location_id or category_id or department_id:
            events = [e for e in events if e.asset_id in asset_id_set]
        by_asset: dict[int, dict[str, Any]] = {}
        for e in events:
            if not e.asset:
                continue
            row = by_asset.setdefault(e.asset_id, {
                "asset_id": e.asset.asset_id, "name": e.asset.name,
                "cat": e.asset.category.name if e.asset.category else "",
                "events": 0, "mins": 0,
            })
            row["events"] += 1
            row["mins"] += int(e.downtime_minutes or 0)
        headers = ["Asset ID", "Asset Name", "Category", "Service Events", "Total Downtime (min)", "Total Downtime (hrs)"]
        rows = [
            [r["asset_id"], r["name"], r["cat"], r["events"], r["mins"], round(r["mins"] / 60.0, 2)]
            for r in sorted(by_asset.values(), key=lambda x: -x["mins"])
        ]
        return title, headers, rows

    # retired_assets
    headers = ["Asset ID", "Asset Name", "Category", "Manufacturer", "Model", "Serial No", "Last Location", "Purchase Date", "Remarks"]
    retired = [a for a in assets if a.status == "RETIRED"]
    rows = [
        [
            a.asset_id, a.name, a.category.name if a.category else "",
            a.manufacturer, a.model, a.serial_number,
            a.location.name if a.location else "",
            a.purchase_date.isoformat() if a.purchase_date else "-",
            a.remarks or "-",
        ]
        for a in retired
    ]
    return title, headers, rows


@router.get("/analytics", response_model=AnalyticsResponse)
def get_analytics(
    location_id: int | None = Query(default=None),
    category_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    today = date.today()
    aq = db.query(Asset).options(joinedload(Asset.category), joinedload(Asset.location)).filter(Asset.is_archived.is_(False))
    if location_id:
        aq = aq.filter(Asset.location_id == location_id)
    if category_id:
        aq = aq.filter(Asset.category_id == category_id)
    assets = aq.all()

    status_counts: dict[str, int] = {}
    for st in ["WORKING", "NOT_WORKING", "IN_STORE", "UNDER_REPAIR", "RETIRED"]:
        status_counts[st] = sum(1 for a in assets if a.status == st)
    status_dist = [{"name": k.replace("_", " "), "status": k, "value": v} for k, v in status_counts.items()]

    cat_map: dict[str, int] = {}
    for a in assets:
        cname = a.category.name if a.category else "Other"
        cat_map[cname] = cat_map.get(cname, 0) + 1
    cat_dist = [{"name": k, "count": v} for k, v in sorted(cat_map.items(), key=lambda x: -x[1])]

    loc_map: dict[str, dict[str, Any]] = {}
    for a in assets:
        lname = a.location.name if a.location else "Unknown"
        row = loc_map.setdefault(
            lname,
            {"name": lname, "working": 0, "in_store": 0, "faulty": 0, "retired": 0, "total": 0},
        )
        row["total"] += 1
        if a.status == "WORKING":
            row["working"] += 1
        elif a.status == "IN_STORE":
            row["in_store"] += 1
        elif a.status in {"NOT_WORKING", "UNDER_REPAIR"}:
            row["faulty"] += 1
        elif a.status == "RETIRED":
            row["retired"] += 1
    station_dist = sorted(loc_map.values(), key=lambda x: -x["total"])[:12]

    # Monthly fault & resolution trends (last 6 months from tickets)
    tq = db.query(MaintenanceTicket)
    if location_id:
        tq = tq.filter(MaintenanceTicket.location_id == location_id)
    tickets = tq.all()
    if category_id:
        tickets = [t for t in tickets if t.asset and t.asset.category_id == category_id]

    months: list[tuple[str, int, int]] = []
    for offset in range(5, -1, -1):
        m_date = (today.replace(day=1) - timedelta(days=offset * 28)).replace(day=1)
        label = m_date.strftime("%b %Y")
        ym = (m_date.year, m_date.month)
        reported_c = sum(1 for t in tickets if (t.reported_at.year, t.reported_at.month) == ym)
        resolved_c = sum(1 for t in tickets if t.resolved_at and (t.resolved_at.year, t.resolved_at.month) == ym)
        months.append((label, reported_c, resolved_c))
    # Deduplicate month labels if 28-day step landed twice in same month
    seen_m = set()
    monthly_trends = []
    for label, rep_c, res_c in months:
        if label not in seen_m:
            seen_m.add(label)
            monthly_trends.append({"month": label, "reported": rep_c, "resolved": res_c})

    # Warranty overview
    expired_c = sum(1 for a in assets if a.warranty_end and a.warranty_end < today and a.status != "RETIRED")
    exp_30_c = sum(1 for a in assets if a.warranty_end and today <= a.warranty_end <= today + timedelta(days=30) and a.status != "RETIRED")
    exp_90_c = sum(1 for a in assets if a.warranty_end and today + timedelta(days=30) < a.warranty_end <= today + timedelta(days=90) and a.status != "RETIRED")
    valid_c = sum(1 for a in assets if a.warranty_end and a.warranty_end > today + timedelta(days=90) and a.status != "RETIRED")
    warranty_overview = [
        {"bucket": "Expired", "count": expired_c},
        {"bucket": "Expiring <=30d", "count": exp_30_c},
        {"bucket": "Expiring 31-90d", "count": exp_90_c},
        {"bucket": "Active >90d", "count": valid_c},
    ]

    resolved_tkts = [t for t in tickets if t.resolved_at and t.reported_at]
    avg_hrs = 0.0
    if resolved_tkts:
        avg_hrs = round(
            sum(
                max(0.1, ((t.resolved_at.replace(tzinfo=timezone.utc) if t.resolved_at.tzinfo is None else t.resolved_at) - (t.reported_at.replace(tzinfo=timezone.utc) if t.reported_at.tzinfo is None else t.reported_at)).total_seconds() / 3600.0)
                for t in resolved_tkts
            )
            / len(resolved_tkts),
            1,
        )

    return AnalyticsResponse(
        status_distribution=status_dist,
        category_distribution=cat_dist,
        station_distribution=station_dist,
        monthly_fault_trends=monthly_trends,
        warranty_overview=warranty_overview,
        ticket_metrics={
            "total": len(tickets),
            "open": sum(1 for t in tickets if t.status in {"OPEN", "ASSIGNED", "IN_PROGRESS", "WAITING_SPARE_PARTS"}),
            "resolved": sum(1 for t in tickets if t.status in {"RESOLVED", "CLOSED"}),
            "avg_resolution_hours": avg_hrs,
        },
    )


@router.get("/preview")
def preview_report(
    report_type: str = Query(...),
    location_id: int | None = Query(default=None),
    category_id: int | None = Query(default=None),
    department_id: int | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    title, headers, rows = _build_report_dataset(db, report_type, location_id, category_id, department_id, date_from, date_to)
    return {"report_type": report_type, "title": title, "headers": headers, "rows": rows, "total_rows": len(rows)}


@router.get("/export")
def export_report(
    report_type: str = Query(...),
    format: str = Query(default="csv", pattern=r"^(csv|xlsx|pdf)$"),
    location_id: int | None = Query(default=None),
    category_id: int | None = Query(default=None),
    department_id: int | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    title, headers, rows = _build_report_dataset(db, report_type, location_id, category_id, department_id, date_from, date_to)
    slug = report_type.lower()

    if format == "xlsx":
        content = export_excel_bytes(title, headers, rows)
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="cmrl_{slug}.xlsx"'},
        )
    if format == "pdf":
        content = export_pdf_bytes(title, headers, rows)
        return Response(
            content=content,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="cmrl_{slug}.pdf"'},
        )
    content = export_csv_bytes(headers, rows)
    return Response(
        content=content,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="cmrl_{slug}.csv"'},
    )
