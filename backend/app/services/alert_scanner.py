from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session, joinedload

from app.models.asset import Asset, AssetCategory, AssetLifecycleEvent
from app.models.budget import BudgetPlan
from app.models.operations import MaintenanceTicket
from app.models.service_history import ServiceEvent
from app.models.spare_parts import SparePart
from app.services.budget import compute_budget_actuals_and_forecast
from app.services.lifecycle import create_notification, get_setting_float
from app.services.replacement import analyze_asset_replacement, get_replacement_rules
from app.services.warranty import get_warranty_alert_days, scan_warranty_alerts


def run_full_alert_scan(db: Session) -> dict[str, Any]:
    today = date.today()
    now = datetime.now(timezone.utc)
    created_total = 0

    # 1. Warranty expiry & expired warranties (configurable days, deduplicated, skips retired/disposed/lost)
    warranty_res = scan_warranty_alerts(db, today=today)
    created_total += warranty_res["total_notifications_created"]

    # 2. Scheduled & overdue service inspections
    service_events = (
        db.query(ServiceEvent)
        .options(joinedload(ServiceEvent.asset))
        .filter(ServiceEvent.is_archived.is_(False), ServiceEvent.next_service_date.is_not(None))
        .all()
    )
    overdue_services = 0
    upcoming_services = 0
    for se in service_events:
        if not se.asset or se.asset.is_archived or se.asset.status == "RETIRED":
            continue
        days_until = (se.next_service_date - today).days
        if days_until < 0:
            overdue_services += 1
            n = create_notification(
                db,
                title=f"Overdue Maintenance/Inspection: {se.asset.asset_id}",
                message=f"{se.asset.name} had scheduled service on {se.next_service_date.isoformat()} ({abs(days_until)}d overdue).",
                notification_type="OVERDUE_SERVICE",
                severity="CRITICAL",
                entity_type="ASSET",
                entity_id=se.asset.asset_id,
                target_role="TECHNICIAN",
                dedup_key=f"OVERDUE_SERVICE:{se.asset.asset_id}:{se.next_service_date.isoformat()}",
            )
            if n:
                created_total += 1
        elif days_until <= 14:
            upcoming_services += 1
            n = create_notification(
                db,
                title=f"Scheduled Inspection Due ({days_until}d): {se.asset.asset_id}",
                message=f"{se.asset.name} is due for {se.event_type.replace('_', ' ')} on {se.next_service_date.isoformat()}.",
                notification_type="SCHEDULED_INSPECTION",
                severity="INFO",
                entity_type="ASSET",
                entity_id=se.asset.asset_id,
                target_role="TECHNICIAN",
                dedup_key=f"SCHEDULED_INSPECTION:{se.asset.asset_id}:{se.next_service_date.isoformat()}",
            )
            if n:
                created_total += 1

    # 3. Overdue maintenance tickets
    overdue_tkts = []
    for t in db.query(MaintenanceTicket).filter(MaintenanceTicket.status.notin_(["RESOLVED", "CLOSED"])).all():
        due = t.due_date
        if due and due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        if due and due < now:
            overdue_tkts.append(t)
            n = create_notification(
                db,
                title=f"Overdue Maintenance Ticket: {t.ticket_number}",
                message=f"Ticket {t.ticket_number} ({t.fault_category}) exceeded SLA target.",
                notification_type="OVERDUE_TICKET",
                severity="CRITICAL",
                entity_type="TICKET",
                entity_id=t.ticket_number,
                target_role="TECHNICIAN",
                dedup_key=f"OVERDUE_TICKET:{t.ticket_number}",
                dedup_unread_only=True,
            )
            if n:
                created_total += 1

    # 4. Low stock (AssetCategory store buffer + SparePart stock & reorder alerts)
    cats = db.query(AssetCategory).filter(AssetCategory.is_active.is_(True)).all()
    for c in cats:
        cnt = db.query(Asset).filter(Asset.category_id == c.id, Asset.status == "IN_STORE", Asset.is_archived.is_(False)).count()
        if cnt <= c.low_stock_threshold:
            n = create_notification(
                db,
                title=f"Low Asset Store Buffer: {c.name}",
                message=f"Only {cnt} {c.name} in store (threshold: {c.low_stock_threshold}).",
                notification_type="LOW_STOCK",
                severity="WARNING",
                entity_type="CATEGORY",
                entity_id=c.code,
                target_role="STORE_KEEPER",
                dedup_key=f"LOW_STOCK_CAT:{c.code}",
                dedup_unread_only=True,
            )
            if n:
                created_total += 1

    spare_parts = db.query(SparePart).filter(SparePart.is_active.is_(True)).all()
    low_spares = 0
    reorder_spares = 0
    for sp in spare_parts:
        avail = sp.available_quantity
        if avail <= sp.minimum_stock:
            low_spares += 1
            n = create_notification(
                db,
                title=f"Low Spare Part Stock: {sp.sku}",
                message=f"{sp.name} ({sp.sku}) available qty {avail} <= minimum {sp.minimum_stock}.",
                notification_type="LOW_STOCK",
                severity="WARNING" if avail > 0 else "CRITICAL",
                entity_type="SPARE_PART",
                entity_id=sp.sku,
                target_role="STORE_KEEPER",
                dedup_key=f"LOW_SPARE:{sp.sku}:{avail}",
            )
            if n:
                created_total += 1
        elif avail <= sp.reorder_quantity:
            reorder_spares += 1
            n = create_notification(
                db,
                title=f"Spare Reorder Point Reached: {sp.sku}",
                message=f"{sp.name} ({sp.sku}) available qty {avail} reached reorder point {sp.reorder_quantity}.",
                notification_type="REORDER_ALERT",
                severity="INFO",
                entity_type="SPARE_PART",
                entity_id=sp.sku,
                target_role="STORE_KEEPER",
                dedup_key=f"REORDER_SPARE:{sp.sku}:{avail}",
            )
            if n:
                created_total += 1

    # 5. Budget threshold alerts
    budget_thresh_pct = get_setting_float(db, "budget_alert_threshold_pct", 85.0)
    active_plans = db.query(BudgetPlan).filter(BudgetPlan.status.in_(["APPROVED", "REVISED", "SUBMITTED"])).all()
    for plan in active_plans:
        metrics = compute_budget_actuals_and_forecast(db, plan)
        if metrics["utilization_pct"] >= budget_thresh_pct:
            n = create_notification(
                db,
                title=f"Budget Threshold Reached: {plan.budget_code}",
                message=f"{plan.title} utilization at {metrics['utilization_pct']}% (threshold {budget_thresh_pct}%).",
                notification_type="BUDGET_THRESHOLD",
                severity="CRITICAL" if metrics["utilization_pct"] >= 100 else "WARNING",
                entity_type="BUDGET",
                entity_id=plan.budget_code,
                target_role="ADMIN",
                dedup_key=f"BUDGET_THRESHOLD:{plan.budget_code}:{int(metrics['utilization_pct'] >= 100)}",
            )
            if n:
                created_total += 1

    # 6. Replacement candidates
    rules = get_replacement_rules(db)
    alert_days = get_warranty_alert_days(db)
    active_assets = (
        db.query(Asset)
        .options(joinedload(Asset.category), joinedload(Asset.location), joinedload(Asset.department))
        .filter(Asset.is_archived.is_(False), Asset.status != "RETIRED")
        .all()
    )
    all_events = db.query(ServiceEvent).filter(ServiceEvent.is_archived.is_(False)).all()
    events_by_asset: dict[int, list[ServiceEvent]] = {}
    for e in all_events:
        events_by_asset.setdefault(e.asset_id, []).append(e)

    repl_candidates = 0
    for a in active_assets:
        res = analyze_asset_replacement(a, events_by_asset.get(a.id, []), rules, alert_days, today=today)
        if res["priority"] in {"CRITICAL", "HIGH"}:
            repl_candidates += 1
            n = create_notification(
                db,
                title=f"Replacement Candidate ({res['priority']}): {a.asset_id}",
                message=f"{a.name} recommended for {res['recommendation'].replace('_', ' ')} (score {res['priority_score']}/100).",
                notification_type="REPLACEMENT_CANDIDATE",
                severity="WARNING" if res["priority"] == "HIGH" else "CRITICAL",
                entity_type="ASSET",
                entity_id=a.asset_id,
                target_role="ADMIN",
                dedup_key=f"REPLACEMENT:{a.asset_id}:{res['priority']}",
            )
            if n:
                created_total += 1

    # 7. Pending disposal/retirement approvals
    pending_disposals = (
        db.query(AssetLifecycleEvent)
        .options(joinedload(AssetLifecycleEvent.asset))
        .filter(AssetLifecycleEvent.approval_status == "PENDING_APPROVAL")
        .all()
    )
    for ev in pending_disposals:
        if ev.asset:
            n = create_notification(
                db,
                title=f"Pending {ev.new_stage} Approval: {ev.asset.asset_id}",
                message=f"{ev.asset.name} awaits Admin approval to transition to {ev.new_stage}.",
                notification_type="DISPOSAL_APPROVAL_PENDING",
                severity="WARNING",
                entity_type="ASSET",
                entity_id=ev.asset.asset_id,
                target_role="ADMIN",
                dedup_key=f"PENDING_LIFECYCLE:{ev.id}",
                dedup_unread_only=True,
            )
            if n:
                created_total += 1

    return {
        "alerts_generated": created_total,
        "warranty": warranty_res,
        "overdue_services": overdue_services,
        "upcoming_services": upcoming_services,
        "overdue_tickets": len(overdue_tkts),
        "low_spares": low_spares,
        "reorder_spares": reorder_spares,
        "replacement_candidates": repl_candidates,
        "pending_lifecycle_approvals": len(pending_disposals),
    }
