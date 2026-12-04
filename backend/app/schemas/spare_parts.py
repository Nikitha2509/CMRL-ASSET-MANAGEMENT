from datetime import datetime
from decimal import Decimal
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, field_validator


class SpareCategoryCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=24)
    name: str = Field(..., min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=255)


class SpareCategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    name: str
    description: str | None = None
    is_active: bool


class SparePartCreate(BaseModel):
    sku: str | None = Field(default=None, max_length=48)
    barcode: str | None = Field(default=None, max_length=80)
    name: str = Field(..., min_length=2, max_length=180)
    spare_category_id: int
    manufacturer: str = Field(..., min_length=1, max_length=120)
    part_number: str = Field(..., min_length=1, max_length=100)
    unit_of_measure: str = Field(default="PCS", min_length=1, max_length=24)
    unit_cost: Decimal = Field(default=Decimal("0.00"), ge=0)
    quantity_on_hand: int = Field(default=0, ge=0)
    minimum_stock: int = Field(default=2, ge=0)
    maximum_stock: int | None = Field(default=None, ge=0)
    reorder_quantity: int = Field(default=5, ge=0)
    preferred_vendor_id: int | None = None
    location_id: int | None = None
    storage_location: str | None = Field(default=None, max_length=160)
    shelf_bin: str | None = Field(default=None, max_length=64)
    compatible_categories: list[str] = []
    compatible_models: list[str] = []
    notes: str | None = None


class SparePartUpdate(BaseModel):
    barcode: str | None = Field(default=None, max_length=80)
    name: str | None = Field(default=None, min_length=2, max_length=180)
    spare_category_id: int | None = None
    manufacturer: str | None = Field(default=None, min_length=1, max_length=120)
    part_number: str | None = Field(default=None, min_length=1, max_length=100)
    unit_of_measure: str | None = Field(default=None, min_length=1, max_length=24)
    unit_cost: Decimal | None = Field(default=None, ge=0)
    minimum_stock: int | None = Field(default=None, ge=0)
    maximum_stock: int | None = Field(default=None, ge=0)
    reorder_quantity: int | None = Field(default=None, ge=0)
    preferred_vendor_id: int | None = None
    location_id: int | None = None
    storage_location: str | None = Field(default=None, max_length=160)
    shelf_bin: str | None = Field(default=None, max_length=64)
    compatible_categories: list[str] | None = None
    compatible_models: list[str] | None = None
    is_active: bool | None = None
    notes: str | None = None


class SpareStockOperationRequest(BaseModel):
    transaction_type: str = Field(
        ...,
        pattern=r"^(STOCK_IN|STOCK_OUT|ISSUE|RETURN|RESERVE|RELEASE_RESERVATION|ADJUSTMENT|TRANSFER|SCRAP)$",
    )
    quantity: int

    @field_validator("quantity")
    @classmethod
    def check_nonzero(cls, v: int) -> int:
        if v == 0:
            raise ValueError("quantity must be non-zero")
        return v
    unit_cost: Decimal | None = Field(default=None, ge=0)
    ticket_id: int | None = None
    asset_id: int | None = None
    from_location_id: int | None = None
    to_location_id: int | None = None
    reference_no: str | None = Field(default=None, max_length=80)
    remarks: str | None = Field(default=None, max_length=500)
    require_approval: bool = False


class SpareTxnApprovalDecision(BaseModel):
    action: str = Field(..., pattern=r"^(APPROVE|REJECT)$")
    remarks: str | None = Field(default=None, max_length=500)


class SparePartOut(BaseModel):
    id: int
    sku: str
    barcode: str | None = None
    name: str
    spare_category_id: int
    category_code: str
    category_name: str
    manufacturer: str
    part_number: str
    unit_of_measure: str
    unit_cost: Decimal
    quantity_on_hand: int
    reserved_quantity: int
    available_quantity: int
    minimum_stock: int
    maximum_stock: int | None = None
    reorder_quantity: int
    is_low_stock: bool
    is_reorder_needed: bool
    stock_valuation: Decimal
    preferred_vendor_id: int | None = None
    preferred_vendor_name: str | None = None
    location_id: int | None = None
    location_name: str | None = None
    storage_location: str | None = None
    shelf_bin: str | None = None
    compatible_categories: list[str] = []
    compatible_models: list[str] = []
    is_active: bool
    notes: str | None = None
    attachments: list[dict[str, Any]] = []
    created_at: datetime
    updated_at: datetime


class SpareStockTransactionOut(BaseModel):
    id: int
    transaction_number: str
    spare_part_id: int
    sku: str
    part_name: str
    transaction_type: str
    quantity: int
    quantity_before: int
    quantity_after: int
    reserved_before: int
    reserved_after: int
    unit_cost: Decimal
    total_cost: Decimal
    from_location_name: str | None = None
    to_location_name: str | None = None
    ticket_number: str | None = None
    asset_code: str | None = None
    approval_status: str
    performed_by_name: str
    approved_by_name: str | None = None
    reference_no: str | None = None
    remarks: str | None = None
    created_at: datetime


class SparePartListResponse(BaseModel):
    items: list[SparePartOut]
    total: int
    page: int
    page_size: int
    total_pages: int
    summary: dict[str, Any] = {}
