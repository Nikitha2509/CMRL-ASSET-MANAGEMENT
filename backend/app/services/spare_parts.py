from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.core import User
from app.models.spare_parts import SparePart, SparePartReservation, SpareStockTransaction
from app.services.id_generator import generate_spare_txn_number
from app.services.lifecycle import create_notification, log_audit


def apply_spare_stock_operation(
    db: Session,
    part: SparePart,
    transaction_type: str,
    quantity: int,
    user: User,
    unit_cost: Decimal | None = None,
    ticket_id: int | None = None,
    asset_id: int | None = None,
    from_location_id: int | None = None,
    to_location_id: int | None = None,
    reference_no: str | None = None,
    remarks: str | None = None,
    require_approval: bool = False,
) -> SpareStockTransaction:
    if quantity == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Quantity cannot be zero")
    if transaction_type != "ADJUSTMENT" and quantity < 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Quantity must be positive")

    qty_before = int(part.quantity_on_hand or 0)
    res_before = int(part.reserved_quantity or 0)
    avail_before = qty_before - res_before
    effective_unit_cost = unit_cost if unit_cost is not None else Decimal(str(part.unit_cost or 0))

    role_name = user.role.name.upper() if user.role else ""
    needs_approval = bool(
        require_approval or (transaction_type == "SCRAP" and role_name != "ADMIN")
    )

    qty_after = qty_before
    res_after = res_before

    if not needs_approval:
        if transaction_type == "STOCK_IN":
            qty_after = qty_before + quantity
        elif transaction_type == "RETURN":
            qty_after = qty_before + quantity
            if ticket_id:
                res_rec = (
                    db.query(SparePartReservation)
                    .filter(
                        SparePartReservation.spare_part_id == part.id,
                        SparePartReservation.ticket_id == ticket_id,
                        SparePartReservation.status.in_(["RESERVED", "PARTIALLY_ISSUED", "ISSUED"]),
                    )
                    .first()
                )
                if res_rec:
                    res_rec.status = "RETURNED"
        elif transaction_type in {"STOCK_OUT", "ISSUE", "SCRAP"}:
            # Check if consuming a ticket reservation first
            consumed_from_res = 0
            if ticket_id and transaction_type == "ISSUE":
                res_rec = (
                    db.query(SparePartReservation)
                    .filter(
                        SparePartReservation.spare_part_id == part.id,
                        SparePartReservation.ticket_id == ticket_id,
                        SparePartReservation.status.in_(["RESERVED", "PARTIALLY_ISSUED"]),
                    )
                    .first()
                )
                if res_rec:
                    remaining_res = max(0, res_rec.quantity_reserved - res_rec.quantity_issued)
                    consumed_from_res = min(quantity, remaining_res, res_before)
                    res_rec.quantity_issued += consumed_from_res
                    res_rec.status = "ISSUED" if res_rec.quantity_issued >= res_rec.quantity_reserved else "PARTIALLY_ISSUED"

            unreserved_needed = quantity - consumed_from_res
            if unreserved_needed > avail_before:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Insufficient available stock for '{part.sku}' ({part.name}). Available: {avail_before}, requested: {quantity}.",
                )
            if qty_before - quantity < 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Operation would result in negative stock for '{part.sku}'.",
                )
            qty_after = qty_before - quantity
            res_after = max(0, res_before - consumed_from_res)
        elif transaction_type == "RESERVE":
            if quantity > avail_before:
                create_notification(
                    db,
                    title=f"Spare Part Shortage: {part.sku}",
                    message=f"Requested reservation of {quantity} x {part.name}, but only {avail_before} available.",
                    notification_type="PART_SHORTAGE",
                    severity="WARNING",
                    entity_type="SPARE_PART",
                    entity_id=part.sku,
                    target_role="STORE_KEEPER",
                    dedup_key=f"PART_SHORTAGE:{part.sku}:{ticket_id or 'GENERAL'}",
                    dedup_unread_only=True,
                )
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Insufficient available stock to reserve '{part.sku}'. Available: {avail_before}, requested: {quantity}.",
                )
            res_after = res_before + quantity
            if ticket_id:
                existing_res = (
                    db.query(SparePartReservation)
                    .filter(
                        SparePartReservation.spare_part_id == part.id,
                        SparePartReservation.ticket_id == ticket_id,
                        SparePartReservation.status.in_(["RESERVED", "PARTIALLY_ISSUED"]),
                    )
                    .first()
                )
                if existing_res:
                    existing_res.quantity_reserved += quantity
                else:
                    db.add(
                        SparePartReservation(
                            spare_part_id=part.id,
                            ticket_id=ticket_id,
                            quantity_reserved=quantity,
                            reserved_by=user.id,
                            notes=remarks,
                        )
                    )
        elif transaction_type == "RELEASE_RESERVATION":
            release_qty = min(quantity, res_before)
            res_after = res_before - release_qty
            if ticket_id:
                res_rec = (
                    db.query(SparePartReservation)
                    .filter(
                        SparePartReservation.spare_part_id == part.id,
                        SparePartReservation.ticket_id == ticket_id,
                        SparePartReservation.status.in_(["RESERVED", "PARTIALLY_ISSUED"]),
                    )
                    .first()
                )
                if res_rec:
                    res_rec.status = "CANCELLED"
        elif transaction_type == "ADJUSTMENT":
            if qty_before + quantity < res_before:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Adjustment would drop on-hand ({qty_before + quantity}) below reserved quantity ({res_before}) or zero.",
                )
            if qty_before + quantity < 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Adjustment cannot produce negative stock for '{part.sku}'.",
                )
            qty_after = qty_before + quantity
        elif transaction_type == "TRANSFER":
            if quantity > avail_before:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Insufficient available stock to transfer '{part.sku}'.",
                )
            if to_location_id:
                part.location_id = to_location_id

        part.quantity_on_hand = qty_after
        part.reserved_quantity = res_after

    total_cost = (Decimal(abs(quantity)) * effective_unit_cost).quantize(Decimal("0.01"))
    txn = SpareStockTransaction(
        transaction_number=generate_spare_txn_number(db),
        spare_part_id=part.id,
        transaction_type=transaction_type,
        quantity=quantity,
        quantity_before=qty_before,
        quantity_after=qty_after,
        reserved_before=res_before,
        reserved_after=res_after,
        unit_cost=effective_unit_cost,
        total_cost=total_cost,
        from_location_id=from_location_id or part.location_id,
        to_location_id=to_location_id,
        ticket_id=ticket_id,
        asset_id=asset_id,
        approval_status="PENDING" if needs_approval else "COMPLETED",
        requested_by=user.id,
        approved_by=None if needs_approval else user.id,
        performed_by=user.id,
        reference_no=reference_no,
        remarks=remarks,
    )
    db.add(txn)
    db.flush()

    if not needs_approval:
        avail_after = qty_after - res_after
        if avail_after <= part.minimum_stock:
            create_notification(
                db,
                title=f"Low Spare Part Stock: {part.sku}",
                message=f"{part.name} ({part.sku}) available stock is {avail_after} {part.unit_of_measure} (min: {part.minimum_stock}).",
                notification_type="LOW_STOCK",
                severity="CRITICAL" if avail_after == 0 else "WARNING",
                entity_type="SPARE_PART",
                entity_id=part.sku,
                target_role="STORE_KEEPER",
                dedup_key=f"LOW_SPARE:{part.sku}:{avail_after}",
            )
        elif avail_after <= part.reorder_quantity:
            create_notification(
                db,
                title=f"Reorder Point Reached: {part.sku}",
                message=f"{part.name} ({part.sku}) available stock ({avail_after}) reached reorder level ({part.reorder_quantity}).",
                notification_type="REORDER_ALERT",
                severity="INFO",
                entity_type="SPARE_PART",
                entity_id=part.sku,
                target_role="STORE_KEEPER",
                dedup_key=f"REORDER_SPARE:{part.sku}:{avail_after}",
            )
    else:
        create_notification(
            db,
            title=f"Spare Stock Approval Needed: {txn.transaction_number}",
            message=f"{user.full_name} requested {transaction_type} of {quantity} x {part.name} ({part.sku}).",
            notification_type="SPARE_APPROVAL_PENDING",
            severity="WARNING",
            entity_type="SPARE_PART",
            entity_id=part.sku,
            target_role="ADMIN",
            dedup_key=f"SPARE_APPROVAL:{txn.transaction_number}",
        )

    log_audit(
        db,
        user=user,
        action=f"SPARE_{transaction_type}",
        entity_type="SPARE_PART",
        entity_id=part.sku,
        summary=f"Spare {transaction_type} ({quantity} {part.unit_of_measure}) | {part.name}",
        details={"transaction_number": txn.transaction_number, "qty_before": qty_before, "qty_after": qty_after, "status": txn.approval_status},
    )
    return txn


def release_or_return_ticket_parts(db: Session, ticket_id: int, user: User, reason: str = "Ticket cancelled/returned") -> list[SpareStockTransaction]:
    txns: list[SpareStockTransaction] = []
    reservations = (
        db.query(SparePartReservation)
        .filter(
            SparePartReservation.ticket_id == ticket_id,
            SparePartReservation.status.in_(["RESERVED", "PARTIALLY_ISSUED"]),
        )
        .all()
    )
    for res in reservations:
        unissued = max(0, res.quantity_reserved - res.quantity_issued)
        part = db.query(SparePart).filter(SparePart.id == res.spare_part_id).first()
        if part and unissued > 0:
            tx = apply_spare_stock_operation(
                db,
                part=part,
                transaction_type="RELEASE_RESERVATION",
                quantity=unissued,
                user=user,
                ticket_id=ticket_id,
                remarks=reason,
            )
            txns.append(tx)
        res.status = "CANCELLED"
    return txns
