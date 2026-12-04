import math
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.deps import get_current_user, require_roles
from app.core.ws import ws_manager
from app.models.asset import Asset
from app.models.core import SystemSetting, User
from app.models.enums import LifecycleStage
from app.models.service_history import ServiceEvent
from app.schemas.replacement import ReplacementOverrideUpdate, ReplacementRequisitionRequest, ReplacementRulesUpdate
from app.services.export_service import export_csv_bytes, export_excel_bytes, export_pdf_bytes
from app.services.lifecycle import create_notification, log_audit, record_lifecycle_event
from app.services.replacement import analyze_asset_replacement, get_replacement_rules
from app.services.warranty import get_warranty_alert_days

router = APIRouter(prefix="/api/replacement", tags=["Replacement Cost Estimation"])


def _resolve_asset(db: Session, ref: str | int) -> Asset:
    q = db.query(Asset).options(
        joinedload(Asset.category),
        joinedload(Asset.location),
        joinedload(Asset.department),
        joinedload(Asset.vendor),
    )
    if isinstance(ref, int) or (isinstance(ref, str) and ref.isdigit()):
        asset = q.filter(Asset.id == int(ref)).first()
    else:
        asset = q.filter(Asset.asset_id == str(ref).strip().upper()).first()
    if not asset:
        raise HTTPException(status_code=404, detail=f"Asset '{ref}' not found")
    return asset


def _build_all_analyses(
    db: Session,
    category_id: int | None = None,
    location_id: int | None = None,
    department_id: int | None = None,
    priority: str | None = None,
    recommendation: str | None = None,
    search: str | None = None,
    include_retired: bool = False,
):
    rules = get_replacement_rules(db)
    alert_days = get_warranty_alert_days(db)
    today = date.today()

    aq = db.query(Asset).options(
        joinedload(Asset.category),
        joinedload(Asset.location),
        joinedload(Asset.department),
    ).filter(Asset.is_archived.is_(False))
    if not include_retired:
        aq = aq.filter(Asset.status != "RETIRED")
    if category_id:
        aq = aq.filter(Asset.category_id == category_id)
    if location_id:
        aq = aq.filter(Asset.location_id == location_id)
    if department_id:
        aq = aq.filter(Asset.department_id == department_id)
    assets = aq.all()

    all_events = db.query(ServiceEvent).filter(ServiceEvent.is_archived.is_(False)).all()
    events_by_asset: dict[int, list[ServiceEvent]] = {}
    for e in all_events:
        events_by_asset.setdefault(e.asset_id, []).append(e)

    results = [
        analyze_asset_replacement(a, events_by_asset.get(a.id, []), rules, alert_days, today=today)
        for a in assets
    ]
    results.sort(key=lambda r: (-r["priority_score"], -r["repair_vs_replacement_ratio_pct"], r["asset_id"]))

    if priority:
        results = [r for r in results if r["priority"] == priority]
    if recommendation:
        results = [r for r in results if r["recommendation"] == recommendation]
    if search:
        term = search.strip().lower()
        results = [
            r for r in results
            if term in r["asset_id"].lower() or term in r["name"].lower() or term in r["category_name"].lower()
        ]
    return results, rules


@router.get("/analysis")
def get_replacement_analysis(
    category_id: int | None = Query(default=None),
    location_id: int | None = Query(default=None),
    department_id: int | None = Query(default=None),
    priority: str | None = Query(default=None),
    recommendation: str | None = Query(default=None),
    search: str | None = Query(default=None),
    include_retired: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    results, rules = _build_all_analyses(
        db,
        category_id=category_id,
        location_id=location_id,
        department_id=department_id,
        priority=priority,
        recommendation=recommendation,
        search=search,
        include_retired=include_retired,
    )
    total = len(results)
    total_pages = max(1, math.ceil(total / page_size))
    paged = results[(page - 1) * page_size : page * page_size]

    candidates = [r for r in results if r["recommendation"] in {"REPLACE_NOW", "PLAN_REPLACEMENT"}]
    return {
        "items": paged,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "rules": rules,
        "summary": {
            "total_analyzed": total,
            "critical_count": sum(1 for r in results if r["priority"] == "CRITICAL"),
            "high_count": sum(1 for r in results if r["priority"] == "HIGH"),
            "replace_now_count": sum(1 for r in results if r["recommendation"] == "REPLACE_NOW"),
            "plan_replacement_count": sum(1 for r in results if r["recommendation"] == "PLAN_REPLACEMENT"),
            "economically_unfavorable_count": sum(1 for r in results if r["economically_unfavorable"]),
            "estimated_replacement_capex": round(sum(r["current_replacement_cost"] for r in candidates), 2),
            "projected_replacement_capex": round(sum(r["projected_replacement_cost"] for r in candidates), 2),
        },
    }


@router.get("/settings")
def get_replacement_settings(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return get_replacement_rules(db)


@router.put("/settings")
def update_replacement_settings(
    payload: ReplacementRulesUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "FINANCE")),
):
    mapping = {
        "replacement_max_repair_cost_ratio_pct": str(payload.max_repair_cost_ratio_pct),
        "replacement_annual_repair_threshold_pct": str(payload.annual_repair_threshold_pct),
        "replacement_max_unplanned_repairs": str(payload.max_unplanned_repairs),
        "replacement_max_downtime_hours": str(payload.max_downtime_hours),
        "replacement_useful_life_years_default": str(payload.default_useful_life_years),
        "replacement_cost_inflation_pct": str(payload.inflation_rate_pct),
        "high_cost_maintenance_alert_inr": str(payload.high_cost_maintenance_alert_inr),
    }
    for k, v in mapping.items():
        row = db.query(SystemSetting).filter(SystemSetting.key == k).first()
        if row:
            row.value = v
        else:
            db.add(SystemSetting(key=k, value=v, category="REPLACEMENT", description=f"Replacement rule {k}"))

    log_audit(db, user=current_user, action="REPLACEMENT_RULES_UPDATED", entity_type="SETTINGS", entity_id="REPLACEMENT", summary="Updated replacement cost estimation rules")
    db.commit()
    return get_replacement_rules(db)


@router.get("/export")
def export_replacement_report(
    format: str = Query(default="csv", pattern=r"^(csv|xlsx|pdf)$"),
    category_id: int | None = Query(default=None),
    location_id: int | None = Query(default=None),
    department_id: int | None = Query(default=None),
    priority: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    results, _ = _build_all_analyses(db, category_id=category_id, location_id=location_id, department_id=department_id, priority=priority)
    headers = [
        "Asset ID", "Name", "Category", "Purchase (INR)", "Repl. Cost (INR)",
        "Maint Cost (INR)", "Ratio %", "Repairs", "Downtime (h)", "Rem Life (y)",
        "Priority", "Recommendation", "Proposed Date",
    ]
    rows = [
        [
            r["asset_id"], r["name"], r["category_name"], r["purchase_cost"],
            r["current_replacement_cost"], r["accumulated_maintenance_cost"],
            f"{r['repair_vs_replacement_ratio_pct']}%", r["repair_count"],
            r["downtime_hours"], r["remaining_useful_life_years"],
            r["priority"], r["recommendation"], r["proposed_replacement_date"],
        ]
        for r in results
    ]
    if format == "xlsx":
        return Response(
            content=export_excel_bytes("Asset Replacement Candidate Analysis", headers, rows),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="cmrl_replacement_analysis.xlsx"'},
        )
    if format == "pdf":
        return Response(
            content=export_pdf_bytes("Asset Replacement Candidate Analysis", headers, rows),
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="cmrl_replacement_analysis.pdf"'},
        )
    return Response(
        content=export_csv_bytes(headers, rows),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="cmrl_replacement_analysis.csv"'},
    )


@router.get("/assets/{asset_ref}")
def get_single_asset_replacement(
    asset_ref: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    asset = _resolve_asset(db, asset_ref)
    events = db.query(ServiceEvent).filter(ServiceEvent.asset_id == asset.id, ServiceEvent.is_archived.is_(False)).all()
    rules = get_replacement_rules(db)
    alert_days = get_warranty_alert_days(db)
    return analyze_asset_replacement(asset, events, rules, alert_days)


@router.put("/assets/{asset_ref}/override")
def update_asset_replacement_override(
    asset_ref: str,
    payload: ReplacementOverrideUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "FINANCE", "STORE_KEEPER")),
):
    asset = _resolve_asset(db, asset_ref)
    asset.replacement_cost_override = payload.replacement_cost_override
    if payload.useful_life_years is not None:
        asset.useful_life_years = payload.useful_life_years
    if payload.replacement_notes is not None:
        asset.replacement_notes = payload.replacement_notes

    log_audit(db, user=current_user, action="REPLACEMENT_OVERRIDE_UPDATED", entity_type="ASSET", entity_id=asset.asset_id, summary=f"Updated replacement cost override for {asset.asset_id}")
    db.commit()
    events = db.query(ServiceEvent).filter(ServiceEvent.asset_id == asset.id, ServiceEvent.is_archived.is_(False)).all()
    return analyze_asset_replacement(asset, events, get_replacement_rules(db), get_warranty_alert_days(db))


@router.post("/assets/{asset_ref}/requisition")
def trigger_replacement_requisition(
    asset_ref: str,
    payload: ReplacementRequisitionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "FINANCE", "STORE_KEEPER")),
):
    asset = _resolve_asset(db, asset_ref)
    req_num = payload.requisition_number or f"REQ-REPL-{asset.asset_id}"
    asset.requisition_number = req_num
    asset.replacement_notes = payload.remarks or f"Replacement requisition {req_num} initiated by {current_user.full_name}"

    record_lifecycle_event(
        db,
        asset=asset,
        previous_stage=asset.lifecycle_stage,
        new_stage=asset.lifecycle_stage,
        user=current_user,
        reference_number=req_num,
        remarks=f"Replacement requisition initiated ({req_num}): {payload.remarks or 'Economically unfavorable / EOL asset'}",
        details={"action": "REPLACEMENT_REQUISITION", "requisition_number": req_num},
    )
    create_notification(
        db,
        title=f"Replacement Requisition Initiated: {asset.asset_id}",
        message=f"Requisition {req_num} created for {asset.name} by {current_user.full_name}.",
        notification_type="REPLACEMENT_REQUISITION",
        severity="INFO",
        entity_type="ASSET",
        entity_id=asset.asset_id,
        target_role="ADMIN",
        dedup_key=f"REPL_REQ:{asset.asset_id}:{req_num}",
    )
    log_audit(db, user=current_user, action="REPLACEMENT_REQUISITION", entity_type="ASSET", entity_id=asset.asset_id, summary=f"Initiated replacement requisition {req_num} for {asset.asset_id}")
    db.commit()
    ws_manager.broadcast_sync("REPLACEMENT_REQUISITION", {"asset_id": asset.asset_id, "requisition_number": req_num})
    return {"message": f"Replacement requisition {req_num} recorded for {asset.asset_id}", "requisition_number": req_num}
