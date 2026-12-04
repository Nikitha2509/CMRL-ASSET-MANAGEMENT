from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy.orm import Session, joinedload

from app.models.asset import Asset
from app.models.budget import BudgetPlan
from app.models.enums import LifecycleStage
from app.models.operations import MaintenanceTicket
from app.models.service_history import ServiceEvent
from app.models.spare_parts import SpareStockTransaction
from app.services.replacement import analyze_asset_replacement, get_replacement_rules
from app.services.warranty import compute_warranty_state, get_warranty_alert_days


def _period_bounds(fiscal_year: int, period_type: str, quarter: int | None) -> tuple[date, date]:
    if period_type == "QUARTERLY" and quarter in {1, 2, 3, 4}:
        start_month = (quarter - 1) * 3 + 1
        end_month = start_month + 2
        if end_month in {1, 3, 5, 7, 8, 10, 12}:
            end_day = 31
        elif end_month in {4, 6, 9, 11}:
            end_day = 30
        else:
            end_day = 29 if (fiscal_year % 4 == 0 and (fiscal_year % 100 != 0 or fiscal_year % 400 == 0)) else 28
        return date(fiscal_year, start_month, 1), date(fiscal_year, end_month, end_day)
    return date(fiscal_year, 1, 1), date(fiscal_year, 12, 31)


def compute_budget_actuals_and_forecast(db: Session, plan: BudgetPlan) -> dict[str, Any]:
    start_d, end_d = _period_bounds(plan.fiscal_year, plan.period_type, plan.quarter)
    start_dt = datetime.combine(start_d, datetime.min.time(), tzinfo=timezone.utc)
    end_dt = datetime.combine(end_d, datetime.max.time(), tzinfo=timezone.utc)

    aq = db.query(Asset).options(joinedload(Asset.category), joinedload(Asset.location), joinedload(Asset.department)).filter(
        Asset.is_archived.is_(False)
    )
    if plan.department_id:
        aq = aq.filter(Asset.department_id == plan.department_id)
    if plan.category_id:
        aq = aq.filter(Asset.category_id == plan.category_id)
    assets = aq.all()
    asset_ids = {a.id for a in assets}

    # Actual purchase cost in period (excluding replacement-linked if needed, or tracking both)
    actual_procurement = sum(
        float(a.purchase_cost or 0)
        for a in assets
        if a.purchase_date and start_d <= a.purchase_date <= end_d
    )

    # Planned procurement in period (PLANNED / PROCUREMENT_REQUESTED / PROCURED not yet deployed)
    planned_pipeline_procurement = sum(
        float(a.purchase_cost or 0)
        for a in assets
        if a.lifecycle_stage in {LifecycleStage.PLANNED.value, LifecycleStage.PROCUREMENT_REQUESTED.value}
        and (not a.expected_delivery_date or start_d <= a.expected_delivery_date <= end_d)
    )

    # Service events in period -> actual maintenance cost
    events = (
        db.query(ServiceEvent)
        .filter(ServiceEvent.is_archived.is_(False))
        .all()
    )
    scoped_events = [e for e in events if e.asset_id in asset_ids] if (plan.department_id or plan.category_id) else events
    actual_maintenance = 0.0
    for e in scoped_events:
        ev_d = e.event_timestamp.date() if hasattr(e.event_timestamp, "date") else start_d
        if start_d <= ev_d <= end_d:
            actual_maintenance += float(e.total_cost or 0)

    # Actual replacement cost (retired/replaced assets in period)
    actual_replacement = sum(
        float(a.replacement_cost_override or a.purchase_cost or 0)
        for a in assets
        if a.replaced_by_asset_id and a.retirement_date and start_d <= a.retirement_date <= end_d
    )

    # Actual spare parts expenditure (STOCK_IN / ISSUE in period)
    spare_txns = db.query(SpareStockTransaction).all()
    actual_spare_parts = 0.0
    for tx in spare_txns:
        tx_d = tx.created_at.date() if hasattr(tx.created_at, "date") else start_d
        if start_d <= tx_d <= end_d and tx.transaction_type in {"STOCK_IN", "ISSUE"}:
            if tx.asset_id and (plan.department_id or plan.category_id) and tx.asset_id not in asset_ids:
                continue
            actual_spare_parts += float(tx.total_cost or 0)

    # Estimated warranty renewals for warranties ending in period (~12% of asset purchase cost)
    alert_days = get_warranty_alert_days(db)
    est_warranty_renewals = 0.0
    for a in assets:
        if a.warranty_end and start_d <= a.warranty_end <= end_d and a.status != "RETIRED":
            est_warranty_renewals += float(a.purchase_cost or 60000) * 0.12

    # Open tickets likely maintenance cost
    open_tickets = db.query(MaintenanceTicket).filter(MaintenanceTicket.status.notin_(["RESOLVED", "CLOSED"])).all()
    if plan.department_id or plan.category_id:
        open_tickets = [t for t in open_tickets if t.asset_id in asset_ids]
    likely_open_ticket_cost = sum(
        18000.0 if t.priority == "CRITICAL" else (9500.0 if t.priority == "HIGH" else 4500.0)
        for t in open_tickets
    )

    # Replacement candidates forecasted replacement cost
    rules = get_replacement_rules(db)
    events_by_asset: dict[int, list[ServiceEvent]] = {}
    for e in scoped_events:
        events_by_asset.setdefault(e.asset_id, []).append(e)
    forecasted_replacement_demand = 0.0
    for a in assets:
        if a.status == "RETIRED":
            continue
        analysis = analyze_asset_replacement(a, events_by_asset.get(a.id, []), rules, alert_days)
        if analysis["recommendation"] in {"REPLACE_NOW", "PLAN_REPLACEMENT"}:
            forecasted_replacement_demand += analysis["current_replacement_cost"]

    planned_procurement = float(plan.planned_procurement_budget or 0)
    planned_maintenance = float(plan.maintenance_budget or 0)
    planned_replacement = float(plan.replacement_budget or 0)
    planned_spare_parts = float(plan.spare_parts_budget or 0)
    planned_warranty = float(plan.warranty_renewal_budget or 0)

    total_planned = round(
        planned_procurement + planned_maintenance + planned_replacement + planned_spare_parts + planned_warranty, 2
    )
    total_actual = round(
        actual_procurement + actual_maintenance + actual_replacement + actual_spare_parts, 2
    )
    total_forecasted_demand = round(
        planned_pipeline_procurement + actual_maintenance + likely_open_ticket_cost + forecasted_replacement_demand + est_warranty_renewals,
        2,
    )
    variance = round(total_planned - total_actual, 2)
    utilization_pct = round((total_actual / total_planned) * 100.0, 1) if total_planned > 0 else 0.0

    # Multi-year forecast (current year + 3 years)
    infl = float(plan.inflation_rate_pct or 5.0) / 100.0
    growth = float(plan.growth_rate_pct or 2.0) / 100.0
    factor_step = (1.0 + infl) * (1.0 + growth)
    multi_year = []
    for offset in range(0, 4):
        mult = factor_step ** offset
        multi_year.append({
            "fiscal_year": plan.fiscal_year + offset,
            "procurement": round(planned_procurement * mult, 2),
            "maintenance": round(planned_maintenance * mult, 2),
            "replacement": round(planned_replacement * mult, 2),
            "spare_parts": round(planned_spare_parts * mult, 2),
            "warranty_renewal": round(planned_warranty * mult, 2),
            "total": round(total_planned * mult, 2),
        })

    return {
        "period_start": start_d.isoformat(),
        "period_end": end_d.isoformat(),
        "total_planned": total_planned,
        "total_actual": total_actual,
        "total_forecasted_demand": total_forecasted_demand,
        "variance": variance,
        "utilization_pct": utilization_pct,
        "breakdown": [
            {
                "bucket": "Procurement",
                "planned": round(planned_procurement, 2),
                "actual": round(actual_procurement, 2),
                "forecasted_demand": round(planned_procurement + planned_pipeline_procurement, 2),
                "variance": round(planned_procurement - actual_procurement, 2),
            },
            {
                "bucket": "Maintenance",
                "planned": round(planned_maintenance, 2),
                "actual": round(actual_maintenance, 2),
                "forecasted_demand": round(actual_maintenance + likely_open_ticket_cost, 2),
                "variance": round(planned_maintenance - actual_maintenance, 2),
            },
            {
                "bucket": "Replacement",
                "planned": round(planned_replacement, 2),
                "actual": round(actual_replacement, 2),
                "forecasted_demand": round(forecasted_replacement_demand, 2),
                "variance": round(planned_replacement - actual_replacement, 2),
            },
            {
                "bucket": "Spare Parts",
                "planned": round(planned_spare_parts, 2),
                "actual": round(actual_spare_parts, 2),
                "forecasted_demand": round(max(planned_spare_parts, actual_spare_parts), 2),
                "variance": round(planned_spare_parts - actual_spare_parts, 2),
            },
            {
                "bucket": "Warranty Renewals",
                "planned": round(planned_warranty, 2),
                "actual": 0.0,
                "forecasted_demand": round(est_warranty_renewals, 2),
                "variance": round(planned_warranty, 2),
            },
        ],
        "likely_open_ticket_cost": round(likely_open_ticket_cost, 2),
        "estimated_warranty_renewals": round(est_warranty_renewals, 2),
        "forecasted_replacement_demand": round(forecasted_replacement_demand, 2),
        "multi_year_forecast": multi_year,
    }
