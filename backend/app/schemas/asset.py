from datetime import date, datetime
from decimal import Decimal
from typing import Any
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.master import CategoryOut, DepartmentOut, LocationOut, VendorOut


class AssetCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    category_id: int
    manufacturer: str = Field(..., min_length=1, max_length=120)
    model: str = Field(..., min_length=1, max_length=120)
    serial_number: str = Field(..., min_length=2, max_length=120)
    purchase_date: date | None = None
    purchase_cost: Decimal | None = Field(default=None, ge=0)
    warranty_start: date | None = None
    warranty_end: date | None = None
    warranty_provider: str | None = Field(default=None, max_length=160)
    warranty_type: str | None = Field(default=None, max_length=60)
    warranty_coverage: str | None = Field(default=None, max_length=255)
    warranty_contact: str | None = Field(default=None, max_length=200)
    warranty_claim_number: str | None = Field(default=None, max_length=80)
    warranty_terms: str | None = None
    vendor_id: int | None = None
    location_id: int
    department_id: int | None = None
    assigned_to_name: str | None = Field(default=None, max_length=120)
    assigned_to_user_id: int | None = None
    lifecycle_stage: str | None = Field(default=None)
    procurement_request_date: date | None = None
    purchase_order_ref: str | None = Field(default=None, max_length=80)
    requisition_number: str | None = Field(default=None, max_length=80)
    expected_delivery_date: date | None = None
    received_date: date | None = None
    receiving_inspector: str | None = Field(default=None, max_length=120)
    useful_life_years: int | None = Field(default=None, ge=1, le=50)
    description: str | None = None
    remarks: str | None = None


class AssetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    manufacturer: str | None = Field(default=None, min_length=1, max_length=120)
    model: str | None = Field(default=None, min_length=1, max_length=120)
    serial_number: str | None = Field(default=None, min_length=2, max_length=120)
    purchase_date: date | None = None
    purchase_cost: Decimal | None = Field(default=None, ge=0)
    warranty_start: date | None = None
    warranty_end: date | None = None
    warranty_provider: str | None = Field(default=None, max_length=160)
    warranty_type: str | None = Field(default=None, max_length=60)
    warranty_coverage: str | None = Field(default=None, max_length=255)
    warranty_contact: str | None = Field(default=None, max_length=200)
    warranty_claim_number: str | None = Field(default=None, max_length=80)
    warranty_terms: str | None = None
    vendor_id: int | None = None
    department_id: int | None = None
    assigned_to_name: str | None = Field(default=None, max_length=120)
    assigned_to_user_id: int | None = None
    useful_life_years: int | None = Field(default=None, ge=1, le=50)
    replacement_cost_override: Decimal | None = Field(default=None, ge=0)
    replacement_notes: str | None = None
    description: str | None = None
    remarks: str | None = None


class WarrantyUpdate(BaseModel):
    warranty_start: date | None = None
    warranty_end: date | None = None
    warranty_provider: str | None = Field(default=None, max_length=160)
    warranty_type: str | None = Field(default=None, max_length=60)
    warranty_coverage: str | None = Field(default=None, max_length=255)
    warranty_contact: str | None = Field(default=None, max_length=200)
    warranty_claim_number: str | None = Field(default=None, max_length=80)
    warranty_terms: str | None = None


class AssetStatusChange(BaseModel):
    new_status: str = Field(..., pattern=r"^(WORKING|NOT_WORKING|IN_STORE|UNDER_REPAIR|RETIRED)$")
    remarks: str = Field(..., min_length=2, max_length=500)
    assigned_to_name: str | None = None
    location_id: int | None = None


class LifecycleTransitionRequest(BaseModel):
    new_stage: str = Field(
        ...,
        pattern=r"^(PLANNED|PROCUREMENT_REQUESTED|PROCURED|RECEIVED|IN_STORE|ASSIGNED|WORKING|UNDER_REPAIR|RETIRED|DISPOSED|LOST|DAMAGED)$",
    )
    remarks: str | None = Field(default=None, max_length=1000)
    location_id: int | None = None
    assigned_to_name: str | None = Field(default=None, max_length=120)
    reference_number: str | None = Field(default=None, max_length=80)
    require_approval: bool = False
    # Procurement / Receiving / Disposal fields
    procurement_request_date: date | None = None
    purchase_order_ref: str | None = Field(default=None, max_length=80)
    requisition_number: str | None = Field(default=None, max_length=80)
    expected_delivery_date: date | None = None
    received_date: date | None = None
    receiving_inspector: str | None = Field(default=None, max_length=120)
    commissioning_date: date | None = None
    deployment_date: date | None = None
    retirement_date: date | None = None
    retirement_reason: str | None = None
    disposal_date: date | None = None
    disposal_method: str | None = Field(default=None, max_length=80)
    disposal_vendor: str | None = Field(default=None, max_length=160)
    disposal_cost_or_recovery: Decimal | None = None
    final_disposition_ref: str | None = Field(default=None, max_length=120)
    disposal_checklist: dict[str, Any] | None = None


class LifecycleApprovalDecision(BaseModel):
    action: str = Field(..., pattern=r"^(APPROVE|REJECT)$")
    remarks: str | None = Field(default=None, max_length=500)


class ProcurementUpdate(BaseModel):
    procurement_request_date: date | None = None
    purchase_order_ref: str | None = Field(default=None, max_length=80)
    requisition_number: str | None = Field(default=None, max_length=80)
    expected_delivery_date: date | None = None
    received_date: date | None = None
    receiving_inspector: str | None = Field(default=None, max_length=120)
    commissioning_date: date | None = None
    deployment_date: date | None = None


class DisposalChecklistUpdate(BaseModel):
    disposal_checklist: dict[str, Any]
    disposal_method: str | None = Field(default=None, max_length=80)
    disposal_vendor: str | None = Field(default=None, max_length=160)
    disposal_cost_or_recovery: Decimal | None = None
    final_disposition_ref: str | None = Field(default=None, max_length=120)


class AssetLifecycleEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    asset_id: int
    previous_stage: str | None = None
    new_stage: str
    location_id: int | None = None
    location_name: str | None = None
    custodian_name: str | None = None
    actor_id: int | None = None
    actor_name: str
    approved_by_id: int | None = None
    approved_by_name: str | None = None
    approval_status: str
    reference_number: str | None = None
    remarks: str | None = None
    details: dict[str, Any] = {}
    event_at: datetime


class UserMini(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    employee_id: str
    full_name: str
    username: str


class AssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    asset_id: str
    name: str
    category: CategoryOut
    manufacturer: str
    model: str
    serial_number: str
    purchase_date: date | None = None
    purchase_cost: Decimal | None = None
    warranty_start: date | None = None
    warranty_end: date | None = None
    warranty_provider: str | None = None
    warranty_type: str | None = None
    warranty_coverage: str | None = None
    warranty_contact: str | None = None
    warranty_claim_number: str | None = None
    warranty_terms: str | None = None
    warranty_contract_url: str | None = None
    warranty_state: str = "MISSING"
    warranty_days_remaining: int | None = None
    vendor: VendorOut | None = None
    location: LocationOut
    department: DepartmentOut | None = None
    assigned_to_name: str | None = None
    assigned_to_user_id: int | None = None
    status: str
    lifecycle_stage: str = "IN_STORE"
    procurement_request_date: date | None = None
    purchase_order_ref: str | None = None
    requisition_number: str | None = None
    expected_delivery_date: date | None = None
    received_date: date | None = None
    receiving_inspector: str | None = None
    commissioning_date: date | None = None
    deployment_date: date | None = None
    retirement_date: date | None = None
    retirement_reason: str | None = None
    disposal_date: date | None = None
    disposal_method: str | None = None
    disposal_vendor: str | None = None
    disposal_cost_or_recovery: Decimal | None = None
    final_disposition_ref: str | None = None
    disposal_checklist: dict[str, Any] = {}
    replaced_by_asset_id: str | None = None
    useful_life_years: int | None = None
    replacement_cost_override: Decimal | None = None
    replacement_notes: str | None = None
    description: str | None = None
    remarks: str | None = None
    qr_code_data: str
    qr_image_url: str | None = None
    photo_url: str | None = None
    invoice_url: str | None = None
    is_archived: bool
    created_at: datetime
    updated_at: datetime


class AssetListResponse(BaseModel):
    items: list[AssetOut]
    total: int
    page: int
    page_size: int
    total_pages: int


class StatusHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    previous_status: str | None = None
    new_status: str
    changed_by: int | None = None
    changed_by_name: str | None = None
    remarks: str | None = None
    changed_at: datetime


class AssetJourneyEvent(BaseModel):
    id: str
    event_type: str
    title: str
    subtitle: str | None = None
    timestamp: datetime
    actor_name: str
    status: str | None = None
    remarks: str | None = None
