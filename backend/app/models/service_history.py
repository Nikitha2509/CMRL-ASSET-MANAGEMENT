from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.core import utcnow


class ServiceEvent(Base):
    __tablename__ = "service_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    service_number: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id", ondelete="CASCADE"), nullable=False, index=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("maintenance_tickets.id"), nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    event_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    findings: Mapped[str | None] = mapped_column(Text, nullable=True)
    actions_performed: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_service_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    work_result: Mapped[str] = mapped_column(String(32), default="COMPLETED", nullable=False, index=True)
    technician_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"), nullable=True, index=True)
    service_provider: Mapped[str | None] = mapped_column(String(160), nullable=True)
    labor_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    parts_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False, index=True)
    downtime_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    downtime_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    downtime_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status_before: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status_after: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    parts_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    warranty_claim_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    is_unplanned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    asset: Mapped["Asset"] = relationship("Asset")  # type: ignore[name-defined]
    ticket: Mapped["MaintenanceTicket | None"] = relationship("MaintenanceTicket")  # type: ignore[name-defined]
    technician: Mapped["User | None"] = relationship("User", foreign_keys=[technician_id])  # type: ignore[name-defined]
    vendor: Mapped["Vendor | None"] = relationship("Vendor")  # type: ignore[name-defined]
    creator: Mapped["User | None"] = relationship("User", foreign_keys=[created_by])  # type: ignore[name-defined]
    parts_used: Mapped[list["ServiceEventPart"]] = relationship(
        "ServiceEventPart", back_populates="service_event", cascade="all, delete-orphan"
    )


class ServiceEventPart(Base):
    __tablename__ = "service_event_parts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    service_event_id: Mapped[int] = mapped_column(
        ForeignKey("service_events.id", ondelete="CASCADE"), nullable=False, index=True
    )
    spare_part_id: Mapped[int | None] = mapped_column(ForeignKey("spare_parts.id"), nullable=True, index=True)
    part_name: Mapped[str] = mapped_column(String(160), nullable=False)
    part_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    stock_transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("spare_stock_transactions.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    service_event: Mapped["ServiceEvent"] = relationship("ServiceEvent", back_populates="parts_used")
    spare_part: Mapped["SparePart | None"] = relationship("SparePart")  # type: ignore[name-defined]
