from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.deps import get_current_user, require_roles
from app.core.ws import ws_manager
from app.models.budget import BudgetLineItem, BudgetPlan
from app.models.core import Department, SystemSetting, User
from app.schemas.budget import (
    BudgetDecisionRequest,
    BudgetLineItemOut,
    BudgetPlanCreate,
    BudgetPlanOut,
    BudgetPlanUpdate,
    BudgetRejectRequest,
)
from app.services.budget import compute_budget_actuals_and_forecast
from app.services.export_service import export_csv_bytes, export_excel_bytes, export_pdf_bytes
from app.services.id_generator import generate_budget_code
from app.services.lifecycle import create_notification, log_audit

router = APIRouter(prefix="/api/budgets", tags=["Budget Forecasting"])


def _load_plan(db: Session, plan_id: int) -> BudgetPlan:
    plan = (
        db.query(BudgetPlan)
        .options(
            joinedload(BudgetPlan.department),
            joinedload(BudgetPlan.category),
            joinedload(BudgetPlan.creator),
            joinedload(BudgetPlan.approver),
            joinedload(BudgetPlan.rejector),
            joinedload(BudgetPlan.line_items).joinedload(BudgetLineItem.department),
            joinedload(BudgetPlan.line_items).joinedload(BudgetLineItem.category),
        )
        .filter(BudgetPlan.id == plan_id)
        .first()
    )
    if not plan:
        raise HTTPException(status_code=404, detail="Budget plan not found")
    return plan


def _plan_to_out(db: Session, plan: BudgetPlan) -> BudgetPlanOut:
    metrics = compute_budget_actuals_and_forecast(db, plan)
    return BudgetPlanOut(
        id=plan.id,
        budget_code=plan.budget_code,
        title=plan.title,
        fiscal_year=plan.fiscal_year,
        period_type=plan.period_type,
        quarter=plan.quarter,
        version=plan.version,
        status=plan.status,
        department_id=plan.department_id,
        department_name=plan.department.name if plan.department else "All Departments",
        category_id=plan.category_id,
        category_name=plan.category.name if plan.category else "All Categories",
        planned_procurement_budget=plan.planned_procurement_budget,
        maintenance_budget=plan.maintenance_budget,
        replacement_budget=plan.replacement_budget,
        spare_parts_budget=plan.spare_parts_budget,
        warranty_renewal_budget=plan.warranty_renewal_budget,
        inflation_rate_pct=plan.inflation_rate_pct,
        growth_rate_pct=plan.growth_rate_pct,
        approved_budget_total=plan.approved_budget_total,
        assumptions=plan.assumptions or {},
        notes=plan.notes,
        created_by_name=plan.creator.full_name if plan.creator else "System",
        approved_by_name=plan.approver.full_name if plan.approver else None,
        approved_at=plan.approved_at,
        rejected_by_name=plan.rejector.full_name if plan.rejector else None,
        rejected_at=plan.rejected_at,
        decision_reason=plan.decision_reason,
        created_at=plan.created_at,
        updated_at=plan.updated_at,
        line_items=[
            BudgetLineItemOut(
                id=li.id,
                item_type=li.item_type,
                department_id=li.department_id,
                department_name=li.department.name if li.department else None,
                category_id=li.category_id,
                category_name=li.category.name if li.category else None,
                description=li.description,
                planned_quantity=li.planned_quantity,
                unit_cost=li.unit_cost,
                planned_amount=li.planned_amount,
                actual_amount=li.actual_amount,
                fiscal_quarter=li.fiscal_quarter,
                notes=li.notes,
            )
            for li in (plan.line_items or [])
        ],
        metrics=metrics,
    )


@router.get("")
def list_budget_plans(
    fiscal_year: int | None = Query(default=None),
    period_type: str | None = Query(default=None),
    department_id: int | None = Query(default=None),
    category_id: int | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    q = db.query(BudgetPlan).options(
        joinedload(BudgetPlan.department),
        joinedload(BudgetPlan.category),
        joinedload(BudgetPlan.creator),
        joinedload(BudgetPlan.approver),
        joinedload(BudgetPlan.rejector),
        joinedload(BudgetPlan.line_items).joinedload(BudgetLineItem.department),
        joinedload(BudgetPlan.line_items).joinedload(BudgetLineItem.category),
    )
    if fiscal_year:
        q = q.filter(BudgetPlan.fiscal_year == fiscal_year)
    if period_type:
        q = q.filter(BudgetPlan.period_type == period_type)
    if department_id:
        q = q.filter(BudgetPlan.department_id == department_id)
    if category_id:
        q = q.filter(BudgetPlan.category_id == category_id)
    if status_filter:
        q = q.filter(BudgetPlan.status == status_filter)

    plans = q.order_by(BudgetPlan.fiscal_year.desc(), BudgetPlan.version.desc(), BudgetPlan.id.desc()).all()
    items = [_plan_to_out(db, p) for p in plans]

    # Department breakdown across plans
    dept_rows: dict[str, dict[str, float]] = {}
    for p in items:
        dname = p.department_name or "All Departments"
        row = dept_rows.setdefault(dname, {"planned": 0.0, "actual": 0.0, "variance": 0.0})
        row["planned"] += p.metrics.get("total_planned", 0.0)
        row["actual"] += p.metrics.get("total_actual", 0.0)
        row["variance"] += p.metrics.get("variance", 0.0)

    return {
        "items": items,
        "summary": {
            "total_plans": len(items),
            "approved_plans": sum(1 for p in items if p.status == "APPROVED"),
            "total_planned_budget": round(sum(p.metrics.get("total_planned", 0.0) for p in items), 2),
            "total_actual_spend": round(sum(p.metrics.get("total_actual", 0.0) for p in items), 2),
            "total_variance": round(sum(p.metrics.get("variance", 0.0) for p in items), 2),
        },
        "department_breakdown": [{"department": k, **v} for k, v in dept_rows.items()],
    }


@router.get("/export")
def export_budget_forecast(
    format: str = Query(default="csv", pattern=r"^(csv|xlsx|pdf)$"),
    fiscal_year: int | None = Query(default=None),
    department_id: int | None = Query(default=None),
    category_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    q = db.query(BudgetPlan).options(joinedload(BudgetPlan.department), joinedload(BudgetPlan.category))
    if fiscal_year:
        q = q.filter(BudgetPlan.fiscal_year == fiscal_year)
    if department_id:
        q = q.filter(BudgetPlan.department_id == department_id)
    if category_id:
        q = q.filter(BudgetPlan.category_id == category_id)
    plans = q.order_by(BudgetPlan.fiscal_year.desc(), BudgetPlan.budget_code.asc()).all()

    headers = [
        "Budget Code", "Title", "FY", "Period", "Ver", "Status",
        "Department", "Planned Total (INR)", "Actual Spend (INR)", "Variance (INR)", "Utilization %",
    ]
    rows = []
    for p in plans:
        m = compute_budget_actuals_and_forecast(db, p)
        rows.append([
            p.budget_code,
            p.title,
            p.fiscal_year,
            f"{p.period_type}{f' Q{p.quarter}' if p.quarter else ''}",
            f"v{p.version}",
            p.status,
            p.department.name if p.department else "All",
            m["total_planned"],
            m["total_actual"],
            m["variance"],
            f"{m['utilization_pct']}%",
        ])

    if format == "xlsx":
        return Response(
            content=export_excel_bytes("ITAM Budget Forecast & Variance", headers, rows),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="cmrl_budget_forecast.xlsx"'},
        )
    if format == "pdf":
        return Response(
            content=export_pdf_bytes("ITAM Budget Forecast & Variance", headers, rows),
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="cmrl_budget_forecast.pdf"'},
        )
    return Response(
        content=export_csv_bytes(headers, rows),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="cmrl_budget_forecast.csv"'},
    )


@router.get("/{plan_id}", response_model=BudgetPlanOut)
def get_budget_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return _plan_to_out(db, _load_plan(db, plan_id))


@router.post("", response_model=BudgetPlanOut, status_code=status.HTTP_201_CREATED)
def create_budget_plan(
    payload: BudgetPlanCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "FINANCE")),
):
    if payload.period_type == "QUARTERLY" and not payload.quarter:
        raise HTTPException(status_code=400, detail="Quarter (1-4) is required for QUARTERLY budget plans")

    code = generate_budget_code(db, payload.fiscal_year)
    total = (
        payload.planned_procurement_budget
        + payload.maintenance_budget
        + payload.replacement_budget
        + payload.spare_parts_budget
        + payload.warranty_renewal_budget
    ).quantize(Decimal("0.01"))

    plan = BudgetPlan(
        budget_code=code,
        title=payload.title.strip(),
        fiscal_year=payload.fiscal_year,
        period_type=payload.period_type,
        quarter=payload.quarter if payload.period_type == "QUARTERLY" else None,
        version=1,
        status="DRAFT",
        department_id=payload.department_id,
        category_id=payload.category_id,
        planned_procurement_budget=payload.planned_procurement_budget,
        maintenance_budget=payload.maintenance_budget,
        replacement_budget=payload.replacement_budget,
        spare_parts_budget=payload.spare_parts_budget,
        warranty_renewal_budget=payload.warranty_renewal_budget,
        inflation_rate_pct=payload.inflation_rate_pct,
        growth_rate_pct=payload.growth_rate_pct,
        approved_budget_total=total,
        assumptions=payload.assumptions,
        notes=payload.notes,
        created_by=current_user.id,
    )
    db.add(plan)
    db.flush()

    for li in payload.line_items:
        amt = li.planned_amount if li.planned_amount is not None else (Decimal(li.planned_quantity) * li.unit_cost).quantize(Decimal("0.01"))
        db.add(
            BudgetLineItem(
                budget_plan_id=plan.id,
                item_type=li.item_type,
                department_id=li.department_id or payload.department_id,
                category_id=li.category_id or payload.category_id,
                description=li.description.strip(),
                planned_quantity=li.planned_quantity,
                unit_cost=li.unit_cost,
                planned_amount=amt,
                actual_amount=li.actual_amount,
                fiscal_quarter=li.fiscal_quarter,
                notes=li.notes,
            )
        )

    log_audit(db, user=current_user, action="BUDGET_CREATED", entity_type="BUDGET", entity_id=code, summary=f"Created budget plan {code} (FY {payload.fiscal_year})")
    db.commit()
    ws_manager.broadcast_sync("BUDGET_UPDATED", {"budget_code": code})
    return _plan_to_out(db, _load_plan(db, plan.id))


@router.put("/{plan_id}", response_model=BudgetPlanOut)
def update_budget_plan(
    plan_id: int,
    payload: BudgetPlanUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "FINANCE")),
):
    plan = _load_plan(db, plan_id)
    if plan.status == "APPROVED":
        raise HTTPException(status_code=400, detail="Approved budgets are locked. Create a new revision instead.")

    for field in [
        "title", "department_id", "category_id", "planned_procurement_budget",
        "maintenance_budget", "replacement_budget", "spare_parts_budget",
        "warranty_renewal_budget", "inflation_rate_pct", "growth_rate_pct",
        "assumptions", "notes",
    ]:
        val = getattr(payload, field)
        if val is not None:
            setattr(plan, field, val.strip() if isinstance(val, str) else val)

    plan.approved_budget_total = (
        Decimal(str(plan.planned_procurement_budget))
        + Decimal(str(plan.maintenance_budget))
        + Decimal(str(plan.replacement_budget))
        + Decimal(str(plan.spare_parts_budget))
        + Decimal(str(plan.warranty_renewal_budget))
    ).quantize(Decimal("0.01"))

    if payload.line_items is not None:
        db.query(BudgetLineItem).filter(BudgetLineItem.budget_plan_id == plan.id).delete()
        for li in payload.line_items:
            amt = li.planned_amount if li.planned_amount is not None else (Decimal(li.planned_quantity) * li.unit_cost).quantize(Decimal("0.01"))
            db.add(
                BudgetLineItem(
                    budget_plan_id=plan.id,
                    item_type=li.item_type,
                    department_id=li.department_id or plan.department_id,
                    category_id=li.category_id or plan.category_id,
                    description=li.description.strip(),
                    planned_quantity=li.planned_quantity,
                    unit_cost=li.unit_cost,
                    planned_amount=amt,
                    actual_amount=li.actual_amount,
                    fiscal_quarter=li.fiscal_quarter,
                    notes=li.notes,
                )
            )

    log_audit(db, user=current_user, action="BUDGET_UPDATED", entity_type="BUDGET", entity_id=plan.budget_code, summary=f"Updated budget plan {plan.budget_code}")
    db.commit()
    return _plan_to_out(db, _load_plan(db, plan.id))


@router.post("/{plan_id}/submit", response_model=BudgetPlanOut)
def submit_budget_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "FINANCE")),
):
    plan = _load_plan(db, plan_id)
    plan.status = "SUBMITTED"
    log_audit(db, user=current_user, action="BUDGET_SUBMITTED", entity_type="BUDGET", entity_id=plan.budget_code, summary=f"Submitted budget {plan.budget_code} for approval")
    db.commit()
    return _plan_to_out(db, _load_plan(db, plan.id))


@router.post("/{plan_id}/approve", response_model=BudgetPlanOut)
def approve_budget_plan(
    plan_id: int,
    payload: BudgetDecisionRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "FINANCE")),
):
    plan = _load_plan(db, plan_id)
    if plan.status not in {"DRAFT", "SUBMITTED"}:
        raise HTTPException(status_code=400, detail=f"Cannot approve budget in status '{plan.status}'")

    dual_row = db.query(SystemSetting).filter(SystemSetting.key == "enforce_budget_dual_control").first()
    dual_enabled = bool(dual_row and dual_row.value.strip().lower() in {"1", "true", "yes"})
    if dual_enabled and plan.created_by and plan.created_by == current_user.id:
        raise HTTPException(
            status_code=403,
            detail="Budget dual-control policy enabled: creator cannot self-approve this budget plan.",
        )

    plan.status = "APPROVED"
    plan.approved_by = current_user.id
    plan.approved_at = datetime.now(timezone.utc)
    plan.rejected_by = None
    plan.rejected_at = None
    plan.decision_reason = payload.reason.strip() if payload and payload.reason else None
    plan.approved_budget_total = (
        Decimal(str(plan.planned_procurement_budget))
        + Decimal(str(plan.maintenance_budget))
        + Decimal(str(plan.replacement_budget))
        + Decimal(str(plan.spare_parts_budget))
        + Decimal(str(plan.warranty_renewal_budget))
    ).quantize(Decimal("0.01"))
    log_audit(
        db,
        user=current_user,
        action="BUDGET_APPROVED",
        entity_type="BUDGET",
        entity_id=plan.budget_code,
        summary=f"Approved budget {plan.budget_code} (INR {plan.approved_budget_total})",
        details={"reason": plan.decision_reason, "self_approved": plan.created_by == current_user.id},
    )
    db.commit()
    ws_manager.broadcast_sync("BUDGET_APPROVED", {"budget_code": plan.budget_code})
    return _plan_to_out(db, _load_plan(db, plan.id))


@router.post("/{plan_id}/reject", response_model=BudgetPlanOut)
def reject_budget_plan(
    plan_id: int,
    payload: BudgetRejectRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "FINANCE")),
):
    plan = _load_plan(db, plan_id)
    if plan.status not in {"DRAFT", "SUBMITTED"}:
        raise HTTPException(status_code=400, detail=f"Cannot reject budget in status '{plan.status}'")

    reason = payload.reason.strip()
    plan.status = "REJECTED"
    plan.rejected_by = current_user.id
    plan.rejected_at = datetime.now(timezone.utc)
    plan.decision_reason = reason
    if plan.created_by:
        create_notification(
            db,
            title=f"Budget Plan Rejected: {plan.budget_code}",
            message=f"{plan.title} was rejected by {current_user.full_name}: {reason}",
            notification_type="BUDGET_REJECTED",
            severity="WARNING",
            entity_type="BUDGET",
            entity_id=plan.budget_code,
            user_id=plan.created_by,
        )
    log_audit(
        db,
        user=current_user,
        action="BUDGET_REJECTED",
        entity_type="BUDGET",
        entity_id=plan.budget_code,
        summary=f"Rejected budget {plan.budget_code}",
        details={"reason": reason},
    )
    db.commit()
    ws_manager.broadcast_sync("BUDGET_REJECTED", {"budget_code": plan.budget_code})
    return _plan_to_out(db, _load_plan(db, plan.id))


@router.post("/{plan_id}/revise", response_model=BudgetPlanOut, status_code=status.HTTP_201_CREATED)
def revise_budget_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "FINANCE")),
):
    orig = _load_plan(db, plan_id)
    orig.status = "REVISED"
    new_code = generate_budget_code(db, orig.fiscal_year)
    rev = BudgetPlan(
        budget_code=new_code,
        title=orig.title,
        fiscal_year=orig.fiscal_year,
        period_type=orig.period_type,
        quarter=orig.quarter,
        version=orig.version + 1,
        status="DRAFT",
        department_id=orig.department_id,
        category_id=orig.category_id,
        planned_procurement_budget=orig.planned_procurement_budget,
        maintenance_budget=orig.maintenance_budget,
        replacement_budget=orig.replacement_budget,
        spare_parts_budget=orig.spare_parts_budget,
        warranty_renewal_budget=orig.warranty_renewal_budget,
        inflation_rate_pct=orig.inflation_rate_pct,
        growth_rate_pct=orig.growth_rate_pct,
        approved_budget_total=orig.approved_budget_total,
        assumptions=orig.assumptions,
        notes=f"Revision of {orig.budget_code} (v{orig.version})",
        created_by=current_user.id,
    )
    db.add(rev)
    db.flush()
    for li in orig.line_items:
        db.add(
            BudgetLineItem(
                budget_plan_id=rev.id,
                item_type=li.item_type,
                department_id=li.department_id,
                category_id=li.category_id,
                description=li.description,
                planned_quantity=li.planned_quantity,
                unit_cost=li.unit_cost,
                planned_amount=li.planned_amount,
                actual_amount=li.actual_amount,
                fiscal_quarter=li.fiscal_quarter,
                notes=li.notes,
            )
        )
    log_audit(db, user=current_user, action="BUDGET_REVISED", entity_type="BUDGET", entity_id=new_code, summary=f"Created v{rev.version} revision {new_code} from {orig.budget_code}")
    db.commit()
    return _plan_to_out(db, _load_plan(db, rev.id))
