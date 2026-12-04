from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.core import utcnow


class SpareCategory(Base):
    __tablename__ = "spare_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    code: Mapped[str] = mapped_column(String(24), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class SparePart(Base):
    __tablename__ = "spare_parts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    sku: Mapped[str] = mapped_column(String(48), unique=True, nullable=False, index=True)
    barcode: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    spare_category_id: Mapped[int] = mapped_column(ForeignKey("spare_categories.id"), nullable=False, index=True)
    manufacturer: Mapped[str] = mapped_column(String(120), nullable=False)
    part_number: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    unit_of_measure: Mapped[str] = mapped_column(String(24), default="PCS", nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    quantity_on_hand: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reserved_quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    minimum_stock: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    maximum_stock: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reorder_quantity: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    preferred_vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"), nullable=True, index=True)
    location_id: Mapped[int | None] = mapped_column(ForeignKey("locations.id"), nullable=True, index=True)
    storage_location: Mapped[str | None] = mapped_column(String(160), nullable=True)
    shelf_bin: Mapped[str | None] = mapped_column(String(64), nullable=True)
    compatible_categories: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    compatible_models: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    category: Mapped["SpareCategory"] = relationship("SpareCategory")
    preferred_vendor: Mapped["Vendor | None"] = relationship("Vendor")  # type: ignore[name-defined]
    location: Mapped["Location | None"] = relationship("Location")  # type: ignore[name-defined]

    @property
    def available_quantity(self) -> int:
        return max(0, (self.quantity_on_hand or 0) - (self.reserved_quantity or 0))


class SpareStockTransaction(Base):
    __tablename__ = "spare_stock_transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    transaction_number: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    spare_part_id: Mapped[int] = mapped_column(ForeignKey("spare_parts.id"), nullable=False, index=True)
    transaction_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_before: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_after: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_before: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reserved_after: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    from_location_id: Mapped[int | None] = mapped_column(ForeignKey("locations.id"), nullable=True)
    to_location_id: Mapped[int | None] = mapped_column(ForeignKey("locations.id"), nullable=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("maintenance_tickets.id"), nullable=True, index=True)
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), nullable=True, index=True)
    approval_status: Mapped[str] = mapped_column(String(24), default="COMPLETED", nullable=False, index=True)
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    performed_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    reference_no: Mapped[str | None] = mapped_column(String(80), nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)

    spare_part: Mapped["SparePart"] = relationship("SparePart")
    from_location: Mapped["Location | None"] = relationship("Location", foreign_keys=[from_location_id])  # type: ignore[name-defined]
    to_location: Mapped["Location | None"] = relationship("Location", foreign_keys=[to_location_id])  # type: ignore[name-defined]
    ticket: Mapped["MaintenanceTicket | None"] = relationship("MaintenanceTicket")  # type: ignore[name-defined]
    asset: Mapped["Asset | None"] = relationship("Asset")  # type: ignore[name-defined]
    performer: Mapped["User"] = relationship("User", foreign_keys=[performed_by])  # type: ignore[name-defined]
    approver: Mapped["User | None"] = relationship("User", foreign_keys=[approved_by])  # type: ignore[name-defined]


class SparePartReservation(Base):
    __tablename__ = "spare_part_reservations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    spare_part_id: Mapped[int] = mapped_column(ForeignKey("spare_parts.id"), nullable=False, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("maintenance_tickets.id", ondelete="CASCADE"), nullable=False, index=True)
    quantity_reserved: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_issued: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="RESERVED", nullable=False, index=True)
    reserved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    spare_part: Mapped["SparePart"] = relationship("SparePart")
    ticket: Mapped["MaintenanceTicket"] = relationship("MaintenanceTicket")  # type: ignore[name-defined]
    reserver: Mapped["User | None"] = relationship("User", foreign_keys=[reserved_by])  # type: ignore[name-defined]
