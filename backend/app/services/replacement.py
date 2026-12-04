from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.models.asset import Asset
from app.models.enums import LifecycleStage
from app.models.service_history import ServiceEvent
from app.services.lifecycle import get_setting_float, get_setting_int
from app.services.warranty import compute_warranty_state, get_warranty_alert_days

DEFAULT_CATEGORY_USEFUL_LIFE: dict[str, int] = {
    "LAP": 4,
    "PC": 5,
    "SW": 6,
    "CCTV": 5,
    "UPS": 4,
    "PRN": 4,
    "SRV": 6,
    "OTH": 5,
}

DEFAULT_CATEGORY_REPLACEMENT_COST: dict[str, float] = {
    "LAP": 95000.0,
    "PC": 75000.0,
    "SW": 190000.0,
    "CCTV": 85000.0,
    "UPS": 180000.0,
    "PRN": 38000.0,
    "SRV": 650000.0,
    "OTH": 120000.0,
}


def get_replacement_rules(db: Session) -> dict[str, float]:
    return {
        "max_repair_cost_ratio_pct": get_setting_float(db, "replacement_max_repair_cost_ratio_pct", 60.0),
        "annual_repair_threshold_pct": get_setting_float(db, "replacement_annual_repair_threshold_pct", 35.0),
        "max_unplanned_repairs": float(get_setting_int(db, "replacement_max_unplanned_repairs", 4)),
        "max_downtime_hours": get_setting_float(db, "replacement_max_downtime_hours", 72.0),
        "default_useful_life_years": float(get_setting_int(db, "replacement_useful_life_years_default", 5)),
        "inflation_rate_pct": get_setting_float(db, "replacement_cost_inflation_pct", 8.0),
        "high_cost_maintenance_alert_inr": get_setting_float(db, "high_cost_maintenance_alert_inr", 25000.0),
    }


def analyze_asset_replacement(
    asset: Asset,
    events: list[ServiceEvent],
    rules: dict[str, float],
    alert_days: int = 30,
    today: date | None = None,
) -> dict[str, Any]:
    today = today or date.today()
    cat_code = asset.category.code if asset.category else "OTH"
    active_events = [e for e in events if not e.is_archived]

    purchase_cost = float(asset.purchase_cost) if asset.purchase_cost is not None else DEFAULT_CATEGORY_REPLACEMENT_COST.get(cat_code, 80000.0)
    age_days = (today - asset.purchase_date).days if asset.purchase_date else max(0, (today - asset.created_at.date()).days)
    age_years = round(max(0.0, age_days / 365.25), 2)

    useful_life = asset.useful_life_years or DEFAULT_CATEGORY_USEFUL_LIFE.get(cat_code, int(rules["default_useful_life_years"]))
    remaining_life = round(useful_life - age_years, 2)

    inflation_pct = rules["inflation_rate_pct"]
    if asset.replacement_cost_override is not None:
        current_replacement_cost = float(asset.replacement_cost_override)
    else:
        current_replacement_cost = round(purchase_cost * ((1.0 + inflation_pct / 100.0) ** min(age_years, 10.0)), 2)

    repair_events = [
        e for e in active_events if e.event_type in {"REPAIR", "COMPONENT_REPLACEMENT", "WARRANTY_CLAIM"}
    ]
    unplanned_repairs = [
        e for e in active_events if e.is_unplanned or e.event_type in {"REPAIR", "COMPONENT_REPLACEMENT"}
    ]

    accumulated_maint_cost = round(sum(float(e.total_cost or 0) for e in active_events), 2)
    one_year_ago = today - timedelta(days=365)
    last_year_maint_cost = round(
        sum(
            float(e.total_cost or 0)
            for e in active_events
            if (e.event_timestamp.date() if hasattr(e.event_timestamp, "date") else today) >= one_year_ago
        ),
        2,
    )
    effective_years = max(age_years, 1.0)
    annualized_maint_cost = round(accumulated_maint_cost / effective_years, 2)
    total_downtime_hours = round(sum(int(e.downtime_minutes or 0) for e in active_events) / 60.0, 2)

    base_cost = current_replacement_cost if current_replacement_cost > 0 else max(purchase_cost, 1.0)
    repair_ratio_pct = round((accumulated_maint_cost / base_cost) * 100.0, 1)
    annual_ratio_pct = round((last_year_maint_cost / base_cost) * 100.0, 1)

    warranty_state, warranty_days_left = compute_warranty_state(asset, today=today, alert_days=alert_days)

    triggered_rules: list[dict[str, str]] = []
    score = 0

    if repair_ratio_pct >= rules["max_repair_cost_ratio_pct"]:
        score += 35
        triggered_rules.append({
            "code": "CUMULATIVE_COST_RATIO",
            "label": f"Accumulated maintenance ({repair_ratio_pct}%) >= {rules['max_repair_cost_ratio_pct']}% threshold",
        })

    if annual_ratio_pct >= rules["annual_repair_threshold_pct"]:
        score += 25
        triggered_rules.append({
            "code": "ANNUAL_COST_SPIKE",
            "label": f"Last 12m repair spend ({annual_ratio_pct}%) >= {rules['annual_repair_threshold_pct']}% threshold",
        })

    if len(unplanned_repairs) >= int(rules["max_unplanned_repairs"]):
        score += 20
        triggered_rules.append({
            "code": "FREQUENT_UNPLANNED_REPAIRS",
            "label": f"{len(unplanned_repairs)} unplanned repairs >= {int(rules['max_unplanned_repairs'])} limit",
        })

    if total_downtime_hours >= rules["max_downtime_hours"]:
        score += 15
        triggered_rules.append({
            "code": "EXCESSIVE_DOWNTIME",
            "label": f"Downtime {total_downtime_hours}h >= {rules['max_downtime_hours']}h threshold",
        })

    if remaining_life <= 0:
        score += 20
        triggered_rules.append({
            "code": "BEYOND_USEFUL_LIFE",
            "label": f"Age {age_years}y exceeds {useful_life}y useful life",
        })
    elif remaining_life <= 0.75:
        score += 10
        triggered_rules.append({
            "code": "NEARING_END_OF_LIFE",
            "label": f"Only {remaining_life}y remaining of {useful_life}y useful life",
        })

    poor_health = asset.status in {"NOT_WORKING", "UNDER_REPAIR"} or asset.lifecycle_stage == LifecycleStage.DAMAGED.value
    if warranty_state == "EXPIRED" and (poor_health or len(unplanned_repairs) >= 2):
        score += 15
        triggered_rules.append({
            "code": "EXPIRED_WARRANTY_POOR_HEALTH",
            "label": "Warranty expired combined with degraded health / repeated repairs",
        })

    economically_unfavorable = (
        asset.status == "WORKING"
        and (
            repair_ratio_pct >= rules["max_repair_cost_ratio_pct"]
            or annual_ratio_pct >= rules["annual_repair_threshold_pct"]
        )
    )
    if economically_unfavorable:
        triggered_rules.append({
            "code": "ECONOMICALLY_UNFAVORABLE",
            "label": "Operational asset is economically unfavorable to retain due to high upkeep cost",
        })

    score = min(100, score)

    if score >= 65:
        priority = "CRITICAL"
        recommendation = "REPLACE_NOW"
        proposed_date = today + timedelta(days=30)
    elif score >= 40:
        priority = "HIGH"
        recommendation = "PLAN_REPLACEMENT"
        proposed_date = today + timedelta(days=90)
    elif score >= 20:
        priority = "MEDIUM"
        recommendation = "MONITOR"
        proposed_date = today + timedelta(days=180)
    else:
        priority = "LOW" if score > 0 else "NONE"
        recommendation = "RETAIN"
        years_to_eol = max(1, int(round(max(remaining_life, 1.0))))
        proposed_date = today + timedelta(days=365 * years_to_eol)

    confidence = "HIGH" if (asset.purchase_cost is not None and asset.purchase_date is not None) else "MEDIUM"
    if len(active_events) == 0 and asset.purchase_cost is None:
        confidence = "LOW"

    years_until_replace = max(0.0, (proposed_date - today).days / 365.25)
    projected_replacement_cost = round(current_replacement_cost * ((1.0 + inflation_pct / 100.0) ** years_until_replace), 2)
    estimated_future_maint_cost = round(max(annualized_maint_cost, last_year_maint_cost) * max(1.0, years_until_replace), 2)

    return {
        "id": asset.id,
        "asset_id": asset.asset_id,
        "name": asset.name,
        "category_id": asset.category_id,
        "category_code": cat_code,
        "category_name": asset.category.name if asset.category else "",
        "location_id": asset.location_id,
        "location_name": asset.location.name if asset.location else "",
        "department_id": asset.department_id,
        "department_name": asset.department.name if asset.department else None,
        "status": asset.status,
        "lifecycle_stage": asset.lifecycle_stage,
        "purchase_date": asset.purchase_date.isoformat() if asset.purchase_date else None,
        "purchase_cost": round(purchase_cost, 2),
        "has_cost_override": asset.replacement_cost_override is not None,
        "current_replacement_cost": current_replacement_cost,
        "projected_replacement_cost": projected_replacement_cost,
        "accumulated_maintenance_cost": accumulated_maint_cost,
        "last_year_maintenance_cost": last_year_maint_cost,
        "annualized_maintenance_cost": annualized_maint_cost,
        "estimated_future_cost": estimated_future_maint_cost,
        "repair_count": len(repair_events),
        "unplanned_repair_count": len(unplanned_repairs),
        "downtime_hours": total_downtime_hours,
        "asset_age_years": age_years,
        "useful_life_years": useful_life,
        "remaining_useful_life_years": remaining_life,
        "warranty_state": warranty_state,
        "warranty_days_remaining": warranty_days_left,
        "repair_vs_replacement_ratio_pct": repair_ratio_pct,
        "annual_repair_ratio_pct": annual_ratio_pct,
        "priority_score": score,
        "priority": priority,
        "recommendation": recommendation,
        "confidence": confidence,
        "economically_unfavorable": economically_unfavorable,
        "proposed_replacement_date": proposed_date.isoformat(),
        "triggered_rules": triggered_rules,
        "replacement_notes": asset.replacement_notes,
        "replaced_by_asset_id": asset.replaced_by_asset_id,
    }
