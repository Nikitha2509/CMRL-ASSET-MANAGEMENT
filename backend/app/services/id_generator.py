import re
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.asset import Asset
from app.models.budget import BudgetPlan
from app.models.operations import AssetMovement, InventoryTransaction, MaintenanceTicket
from app.models.service_history import ServiceEvent
from app.models.spare_parts import SparePart, SpareStockTransaction


def _extract_max_seq(values: list[str], prefix: str) -> int:
    max_num = 0
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)$")
    for val in values:
        m = pattern.match(val)
        if m:
            num = int(m.group(1))
            if num > max_num:
                max_num = num
    return max_num


def generate_asset_id(db: Session, category_code: str) -> str:
    clean_code = category_code.strip().upper()
    if clean_code in {"LAP", "LAPTOP"}:
        prefix = "CMRL-LAPTOP-"
        existing = db.scalars(select(Asset.asset_id).where(Asset.asset_id.like(f"{prefix}%"))).all()
        if existing:
            next_seq = _extract_max_seq(list(existing), prefix) + 1
            return f"{prefix}{next_seq:03d}"
    prefix = f"CMRL-IT-{clean_code}-"
    existing = db.scalars(select(Asset.asset_id).where(Asset.asset_id.like(f"{prefix}%"))).all()
    next_seq = _extract_max_seq(list(existing), prefix) + 1
    return f"{prefix}{next_seq:04d}"


def generate_ticket_number(db: Session) -> str:
    prefix = "CMRL-TKT-"
    existing = db.scalars(select(MaintenanceTicket.ticket_number).where(MaintenanceTicket.ticket_number.like(f"{prefix}%"))).all()
    next_seq = _extract_max_seq(list(existing), prefix) + 1
    return f"{prefix}{next_seq:04d}"


def generate_movement_number(db: Session) -> str:
    prefix = "CMRL-MOV-"
    existing = db.scalars(select(AssetMovement.movement_number).where(AssetMovement.movement_number.like(f"{prefix}%"))).all()
    next_seq = _extract_max_seq(list(existing), prefix) + 1
    return f"{prefix}{next_seq:04d}"


def generate_transaction_number(db: Session) -> str:
    prefix = "CMRL-TXN-"
    existing = db.scalars(
        select(InventoryTransaction.transaction_number).where(InventoryTransaction.transaction_number.like(f"{prefix}%"))
    ).all()
    next_seq = _extract_max_seq(list(existing), prefix) + 1
    return f"{prefix}{next_seq:04d}"


def generate_service_number(db: Session) -> str:
    prefix = "CMRL-SRV-"
    existing = db.scalars(select(ServiceEvent.service_number).where(ServiceEvent.service_number.like(f"{prefix}%"))).all()
    next_seq = _extract_max_seq(list(existing), prefix) + 1
    return f"{prefix}{next_seq:04d}"


def generate_spare_txn_number(db: Session) -> str:
    prefix = "CMRL-SPT-"
    existing = db.scalars(
        select(SpareStockTransaction.transaction_number).where(SpareStockTransaction.transaction_number.like(f"{prefix}%"))
    ).all()
    next_seq = _extract_max_seq(list(existing), prefix) + 1
    return f"{prefix}{next_seq:04d}"


def generate_spare_sku(db: Session, category_code: str) -> str:
    clean_code = category_code.strip().upper()
    prefix = f"CMRL-SPR-{clean_code}-"
    existing = db.scalars(select(SparePart.sku).where(SparePart.sku.like(f"{prefix}%"))).all()
    next_seq = _extract_max_seq(list(existing), prefix) + 1
    return f"{prefix}{next_seq:04d}"


def generate_budget_code(db: Session, fiscal_year: int) -> str:
    prefix = f"CMRL-BGT-{fiscal_year}-"
    existing = db.scalars(select(BudgetPlan.budget_code).where(BudgetPlan.budget_code.like(f"{prefix}%"))).all()
    next_seq = _extract_max_seq(list(existing), prefix) + 1
    return f"{prefix}{next_seq:02d}"
