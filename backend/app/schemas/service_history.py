from datetime import date, datetime
from decimal import Decimal
from typing import Any
from pydantic import BaseModel, ConfigDict, Field


class ServiceEventPartInput(BaseModel):
    spare_part_id: int | None = None
    part_name: str = Field(..., min_length=1, max_length=160)
    part_number: str | None = Field(default=None, max_length=80)
    quantity: int = Field(default=1, ge=1, le=10000)
    unit_cost: Decimal = Field(default=Decimal("0.00"), ge=0)
    deduct_stock: bool = True


class ServiceEventPartOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    spare_part_id: int | None = None
    part_name: str
    part_number: str | None = None
    quantity: int
    unit_cost: Decimal
    total_cost: Decimal
    stock_transaction_id: int | None = None


class ServiceEventCreate(BaseModel):
    asset_code_or_id: str | int
    ticket_id: int | None = None
    event_type: str = Field(
        ...,
        pattern=r"^(INSPECTION|PREVENTIVE_MAINTENANCE|REPAIR|COMPONENT_REPLACEMENT|WARRANTY_CLAIM|CLEANING|CALIBRATION|SOFTWARE_UPDATE|DISPOSAL|OTHER)$",
    )
    event_timestamp: datetime | None = None
    title: str = Field(..., min_length=2, max_length=200)
    description: str | None = None
    findings: str | None = None
    actions_performed: str | None = None
    next_service_date: date | None = None
    work_result: str = Field(default="COMPLETED", pattern=r"^(COMPLETED|PARTIAL|FAILED|PENDING|DEFERRED)$")
    technician_id: int | None = None
    vendor_id: int | None = None
    service_provider: str | None = Field(default=None, max_length=160)
    labor_cost: Decimal = Field(default=Decimal("0.00"), ge=0)
    parts_cost: Decimal = Field(default=Decimal("0.00"), ge=0)
    downtime_start: datetime | None = None
    downtime_end: datetime | None = None
    downtime_minutes: int | None = Field(default=None, ge=0)
    status_before: str | None = None
    status_after: str | None = None
    parts_summary: str | None = None
    parts_used: list[ServiceEventPartInput] = []
    warranty_claim_number: str | None = Field(default=None, max_length=80)
    is_unplanned: bool = False


class ServiceEventUpdate(BaseModel):
    event_type: str | None = Field(
        default=None,
        pattern=r"^(INSPECTION|PREVENTIVE_MAINTENANCE|REPAIR|COMPONENT_REPLACEMENT|WARRANTY_CLAIM|CLEANING|CALIBRATION|SOFTWARE_UPDATE|DISPOSAL|OTHER)$",
    )
    event_timestamp: datetime | None = None
    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = None
    findings: str | None = None
    actions_performed: str | None = None
    next_service_date: date | None = None
    work_result: str | None = Field(default=None, pattern=r"^(COMPLETED|PARTIAL|FAILED|PENDING|DEFERRED)$")
    technician_id: int | None = None
    vendor_id: int | None = None
    service_provider: str | None = Field(default=None, max_length=160)
    labor_cost: Decimal | None = Field(default=None, ge=0)
    parts_cost: Decimal | None = Field(default=None, ge=0)
    downtime_start: datetime | None = None
    downtime_end: datetime | None = None
    downtime_minutes: int | None = Field(default=None, ge=0)
    status_before: str | None = None
    status_after: str | None = None
    parts_summary: str | None = None
    warranty_claim_number: str | None = Field(default=None, max_length=80)
    is_unplanned: bool | None = None


class ServiceAttachmentOut(BaseModel):
    id: int
    file_name: str
    url: str
    mime_type: str
    file_size: int
    created_at: datetime


class ServiceEventOut(BaseModel):
    id: int
    service_number: str
    asset_db_id: int
    asset_id: str
    asset_name: str
    asset_category: str
    location_name: str
    ticket_id: int | None = None
    ticket_number: str | None = None
    event_type: str
    event_timestamp: datetime
    title: str
    description: str | None = None
    findings: str | None = None
    actions_performed: str | None = None
    next_service_date: date | None = None
    is_next_service_overdue: bool = False
    work_result: str
    technician_id: int | None = None
    technician_name: str | None = None
    vendor_id: int | None = None
    vendor_name: str | None = None
    service_provider: str | None = None
    labor_cost: Decimal
    parts_cost: Decimal
    total_cost: Decimal
    downtime_start: datetime | None = None
    downtime_end: datetime | None = None
    downtime_minutes: int
    status_before: str | None = None
    status_after: str | None = None
    parts_summary: str | None = None
    parts_used: list[ServiceEventPartOut] = []
    warranty_claim_number: str | None = None
    is_unplanned: bool
    is_archived: bool
    attachments: list[ServiceAttachmentOut] = []
    created_by: int | None = None
    created_by_name: str | None = None
    created_at: datetime
    updated_at: datetime


class ServiceHistoryListResponse(BaseModel):
    items: list[ServiceEventOut]
    total: int
    page: int
    page_size: int
    total_pages: int
    summary: dict[str, Any] = {}
