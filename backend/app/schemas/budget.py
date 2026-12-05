from datetime import datetime
from decimal import Decimal
from typing import Any
from pydantic import BaseModel, Field


class BudgetLineItemCreate(BaseModel):
    item_type: str = Field(..., pattern=r"^(PROCUREMENT|MAINTENANCE|REPLACEMENT|SPARE_PARTS|WARRANTY_RENEWAL)$")
    department_id: int | None = None
    category_id: int | None = None
    description: str = Field(..., min_length=2, max_length=255)
    planned_quantity: int = Field(default=1, ge=1)
    unit_cost: Decimal = Field(default=Decimal("0.00"), ge=0)
    planned_amount: Decimal | None = Field(default=None, ge=0)
    actual_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    fiscal_quarter: int | None = Field(default=None, ge=1, le=4)
    notes: str | None = None


class BudgetLineItemOut(BaseModel):
    id: int
    item_type: str
    department_id: int | None = None
    department_name: str | None = None
    category_id: int | None = None
    category_name: str | None = None
    description: str
    planned_quantity: int
    unit_cost: Decimal
    planned_amount: Decimal
    actual_amount: Decimal
    fiscal_quarter: int | None = None
    notes: str | None = None


class BudgetPlanCreate(BaseModel):
    title: str = Field(..., min_length=3, max_length=180)
    fiscal_year: int = Field(..., ge=2020, le=2050)
    period_type: str = Field(default="ANNUAL", pattern=r"^(ANNUAL|QUARTERLY)$")
    quarter: int | None = Field(default=None, ge=1, le=4)
    department_id: int | None = None
    category_id: int | None = None
    planned_procurement_budget: Decimal = Field(default=Decimal("0.00"), ge=0)
    maintenance_budget: Decimal = Field(default=Decimal("0.00"), ge=0)
    replacement_budget: Decimal = Field(default=Decimal("0.00"), ge=0)
    spare_parts_budget: Decimal = Field(default=Decimal("0.00"), ge=0)
    warranty_renewal_budget: Decimal = Field(default=Decimal("0.00"), ge=0)
    inflation_rate_pct: Decimal = Field(default=Decimal("5.00"), ge=0, le=100)
    growth_rate_pct: Decimal = Field(default=Decimal("2.00"), ge=-50, le=100)
    assumptions: dict[str, Any] = {}
    notes: str | None = None
    line_items: list[BudgetLineItemCreate] = []


class BudgetPlanUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=180)
    department_id: int | None = None
    category_id: int | None = None
    planned_procurement_budget: Decimal | None = Field(default=None, ge=0)
    maintenance_budget: Decimal | None = Field(default=None, ge=0)
    replacement_budget: Decimal | None = Field(default=None, ge=0)
    spare_parts_budget: Decimal | None = Field(default=None, ge=0)
    warranty_renewal_budget: Decimal | None = Field(default=None, ge=0)
    inflation_rate_pct: Decimal | None = Field(default=None, ge=0, le=100)
    growth_rate_pct: Decimal | None = Field(default=None, ge=-50, le=100)
    assumptions: dict[str, Any] | None = None
    notes: str | None = None
    line_items: list[BudgetLineItemCreate] | None = None


class BudgetPlanOut(BaseModel):
    id: int
    budget_code: str
    title: str
    fiscal_year: int
    period_type: str
    quarter: int | None = None
    version: int
    status: str
    department_id: int | None = None
    department_name: str | None = None
    category_id: int | None = None
    category_name: str | None = None
    planned_procurement_budget: Decimal
    maintenance_budget: Decimal
    replacement_budget: Decimal
    spare_parts_budget: Decimal
    warranty_renewal_budget: Decimal
    inflation_rate_pct: Decimal
    growth_rate_pct: Decimal
    approved_budget_total: Decimal
    assumptions: dict[str, Any] = {}
    notes: str | None = None
    created_by_name: str | None = None
    approved_by_name: str | None = None
    approved_at: datetime | None = None
    rejected_by_name: str | None = None
    rejected_at: datetime | None = None
    decision_reason: str | None = None
    created_at: datetime
    updated_at: datetime
    line_items: list[BudgetLineItemOut] = []
    metrics: dict[str, Any] = {}


class BudgetDecisionRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class BudgetRejectRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)
