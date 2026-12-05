import math
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user, require_roles
from app.core.ws import ws_manager
from app.models.asset import Asset, Attachment
from app.models.core import User
from app.models.spare_parts import SpareCategory, SparePart, SpareStockTransaction
from app.schemas.spare_parts import (
    SpareCategoryCreate,
    SpareCategoryOut,
    SparePartCreate,
    SparePartListResponse,
    SparePartOut,
    SparePartUpdate,
    SpareStockOperationRequest,
    SpareStockTransactionOut,
    SpareTxnApprovalDecision,
)
from app.services.export_service import export_csv_bytes, export_excel_bytes, export_pdf_bytes
from app.services.id_generator import generate_spare_sku
from app.services.lifecycle import log_audit
from app.services.spare_parts import apply_spare_stock_operation

router = APIRouter(prefix="/api/spare-parts", tags=["Spare Parts Inventory"])

ALLOWED_PART_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}


def _part_to_out(db: Session, sp: SparePart) -> SparePartOut:
    avail = sp.available_quantity
    attachments = (
        db.query(Attachment)
        .filter(Attachment.entity_type == "SPARE_PART", Attachment.entity_id == sp.id)
        .order_by(Attachment.created_at.desc())
        .all()
    )
    valuation = (Decimal(sp.quantity_on_hand or 0) * Decimal(str(sp.unit_cost or 0))).quantize(Decimal("0.01"))
    return SparePartOut(
        id=sp.id,
        sku=sp.sku,
        barcode=sp.barcode,
        name=sp.name,
        spare_category_id=sp.spare_category_id,
        category_code=sp.category.code if sp.category else "",
        category_name=sp.category.name if sp.category else "",
        manufacturer=sp.manufacturer,
        part_number=sp.part_number,
        unit_of_measure=sp.unit_of_measure,
        unit_cost=sp.unit_cost,
        quantity_on_hand=sp.quantity_on_hand,
        reserved_quantity=sp.reserved_quantity,
        available_quantity=avail,
        minimum_stock=sp.minimum_stock,
        maximum_stock=sp.maximum_stock,
        reorder_quantity=sp.reorder_quantity,
        is_low_stock=avail <= sp.minimum_stock,
        is_reorder_needed=avail <= sp.reorder_quantity,
        stock_valuation=valuation,
        preferred_vendor_id=sp.preferred_vendor_id,
        preferred_vendor_name=sp.preferred_vendor.name if sp.preferred_vendor else None,
        location_id=sp.location_id,
        location_name=sp.location.name if sp.location else None,
        storage_location=sp.storage_location,
        shelf_bin=sp.shelf_bin,
        compatible_categories=sp.compatible_categories or [],
        compatible_models=sp.compatible_models or [],
        is_active=sp.is_active,
        notes=sp.notes,
        attachments=[
            {
                "id": a.id,
                "file_name": a.file_name,
                "url": a.stored_path,
                "mime_type": a.mime_type,
                "file_size": a.file_size,
                "created_at": a.created_at,
            }
            for a in attachments
        ],
        created_at=sp.created_at,
        updated_at=sp.updated_at,
    )


def _txn_to_out(tx: SpareStockTransaction) -> SpareStockTransactionOut:
    return SpareStockTransactionOut(
        id=tx.id,
        transaction_number=tx.transaction_number,
        spare_part_id=tx.spare_part_id,
        sku=tx.spare_part.sku if tx.spare_part else "",
        part_name=tx.spare_part.name if tx.spare_part else "",
        transaction_type=tx.transaction_type,
        quantity=tx.quantity,
        quantity_before=tx.quantity_before,
        quantity_after=tx.quantity_after,
        reserved_before=tx.reserved_before,
        reserved_after=tx.reserved_after,
        unit_cost=tx.unit_cost,
        total_cost=tx.total_cost,
        from_location_name=tx.from_location.name if tx.from_location else None,
        to_location_name=tx.to_location.name if tx.to_location else None,
        ticket_number=tx.ticket.ticket_number if tx.ticket else None,
        asset_code=tx.asset.asset_id if tx.asset else None,
        approval_status=tx.approval_status,
        performed_by_name=tx.performer.full_name if tx.performer else "System",
        approved_by_name=tx.approver.full_name if tx.approver else None,
        reference_no=tx.reference_no,
        remarks=tx.remarks,
        created_at=tx.created_at,
    )


def _load_part(db: Session, part_id: int) -> SparePart:
    sp = (
        db.query(SparePart)
        .options(joinedload(SparePart.category), joinedload(SparePart.preferred_vendor), joinedload(SparePart.location))
        .filter(SparePart.id == part_id)
        .first()
    )
    if not sp:
        raise HTTPException(status_code=404, detail="Spare part not found")
    return sp


@router.get("/categories", response_model=list[SpareCategoryOut])
def list_spare_categories(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    cats = db.query(SpareCategory).order_by(SpareCategory.name.asc()).all()
    return [SpareCategoryOut.model_validate(c) for c in cats]


@router.post("/categories", response_model=SpareCategoryOut, status_code=status.HTTP_201_CREATED)
def create_spare_category(
    payload: SpareCategoryCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "STORE_KEEPER")),
):
    code = payload.code.strip().upper()
    if db.query(SpareCategory).filter(or_(SpareCategory.code == code, SpareCategory.name == payload.name.strip())).first():
        raise HTTPException(status_code=409, detail="Spare category code or name already exists")
    cat = SpareCategory(code=code, name=payload.name.strip(), description=payload.description)
    db.add(cat)
    log_audit(db, user=current_user, action="SPARE_CATEGORY_CREATED", entity_type="SPARE_CATEGORY", entity_id=code, summary=f"Created spare category {cat.name}")
    db.commit()
    db.refresh(cat)
    return SpareCategoryOut.model_validate(cat)


@router.get("/transactions", response_model=list[SpareStockTransactionOut])
def list_spare_transactions(
    spare_part_id: int | None = Query(default=None),
    transaction_type: str | None = Query(default=None),
    approval_status: str | None = Query(default=None),
    ticket_id: int | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    q = db.query(SpareStockTransaction).options(
        joinedload(SpareStockTransaction.spare_part),
        joinedload(SpareStockTransaction.from_location),
        joinedload(SpareStockTransaction.to_location),
        joinedload(SpareStockTransaction.ticket),
        joinedload(SpareStockTransaction.asset),
        joinedload(SpareStockTransaction.performer),
        joinedload(SpareStockTransaction.approver),
    )
    if spare_part_id:
        q = q.filter(SpareStockTransaction.spare_part_id == spare_part_id)
    if transaction_type:
        q = q.filter(SpareStockTransaction.transaction_type == transaction_type)
    if approval_status:
        q = q.filter(SpareStockTransaction.approval_status == approval_status)
    if ticket_id:
        q = q.filter(SpareStockTransaction.ticket_id == ticket_id)
    items = q.order_by(SpareStockTransaction.created_at.desc()).limit(limit).all()
    return [_txn_to_out(tx) for tx in items]


@router.post("/transactions/{txn_id}/decision", response_model=SpareStockTransactionOut)
def decide_spare_transaction(
    txn_id: int,
    payload: SpareTxnApprovalDecision,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN")),
):
    tx = (
        db.query(SpareStockTransaction)
        .options(joinedload(SpareStockTransaction.spare_part))
        .filter(SpareStockTransaction.id == txn_id)
        .first()
    )
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found")
    if tx.approval_status != "PENDING":
        raise HTTPException(status_code=400, detail=f"Transaction already {tx.approval_status}")

    reason_text = (payload.remarks or "").strip()
    if payload.action == "REJECT" and len(reason_text) < 3:
        raise HTTPException(status_code=400, detail="Rejection reason (minimum 3 characters) is required")

    part = _load_part(db, tx.spare_part_id)
    tx.approved_by = current_user.id
    if reason_text:
        tx.remarks = f"{tx.remarks or ''}\nDecision: {reason_text}".strip()

    if payload.action == "APPROVE":
        if tx.transaction_type in {"SCRAP", "STOCK_OUT", "ISSUE"}:
            if tx.quantity > part.available_quantity:
                raise HTTPException(status_code=400, detail="Insufficient available stock to approve")
            tx.quantity_before = part.quantity_on_hand
            part.quantity_on_hand = part.quantity_on_hand - tx.quantity
            tx.quantity_after = part.quantity_on_hand
        tx.approval_status = "COMPLETED"
    else:
        tx.approval_status = "REJECTED"

    log_audit(
        db,
        user=current_user,
        action=f"SPARE_TXN_{payload.action}D",
        entity_type="SPARE_PART",
        entity_id=part.sku,
        summary=f"{tx.transaction_number} {payload.action}D",
    )
    db.commit()
    ws_manager.broadcast_sync("SPARE_STOCK_UPDATED", {"sku": part.sku})
    reloaded = (
        db.query(SpareStockTransaction)
        .options(
            joinedload(SpareStockTransaction.spare_part),
            joinedload(SpareStockTransaction.from_location),
            joinedload(SpareStockTransaction.to_location),
            joinedload(SpareStockTransaction.ticket),
            joinedload(SpareStockTransaction.asset),
            joinedload(SpareStockTransaction.performer),
            joinedload(SpareStockTransaction.approver),
        )
        .filter(SpareStockTransaction.id == tx.id)
        .first()
    )
    return _txn_to_out(reloaded)


@router.get("/compatible/{asset_ref}", response_model=list[SparePartOut])
def get_compatible_spare_parts(
    asset_ref: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    aq = db.query(Asset).options(joinedload(Asset.category))
    asset = aq.filter(Asset.id == int(asset_ref)).first() if asset_ref.isdigit() else aq.filter(Asset.asset_id == asset_ref.strip().upper()).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")

    parts = (
        db.query(SparePart)
        .options(joinedload(SparePart.category), joinedload(SparePart.preferred_vendor), joinedload(SparePart.location))
        .filter(SparePart.is_active.is_(True))
        .order_by(SparePart.name.asc())
        .all()
    )
    cat_code = asset.category.code if asset.category else ""
    model_lower = asset.model.lower()
    matched = []
    for sp in parts:
        cats = [c.upper() for c in (sp.compatible_categories or [])]
        models = [m.lower() for m in (sp.compatible_models or [])]
        if (not cats and not models) or cat_code in cats or any(m in model_lower or model_lower in m for m in models):
            matched.append(_part_to_out(db, sp))
    return matched


@router.get("/export")
def export_spare_parts(
    format: str = Query(default="csv", pattern=r"^(csv|xlsx|pdf)$"),
    spare_category_id: int | None = Query(default=None),
    low_stock_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    q = db.query(SparePart).options(joinedload(SparePart.category), joinedload(SparePart.location), joinedload(SparePart.preferred_vendor))
    if spare_category_id:
        q = q.filter(SparePart.spare_category_id == spare_category_id)
    parts = q.order_by(SparePart.sku.asc()).all()
    if low_stock_only:
        parts = [p for p in parts if p.available_quantity <= p.minimum_stock]

    headers = ["SKU", "Name", "Category", "Part No", "On Hand", "Reserved", "Available", "Min Stock", "Unit Cost (INR)", "Valuation (INR)", "Bin"]
    rows = [
        [
            p.sku, p.name, p.category.name if p.category else "", p.part_number,
            p.quantity_on_hand, p.reserved_quantity, p.available_quantity, p.minimum_stock,
            str(p.unit_cost), str(round(p.quantity_on_hand * float(p.unit_cost or 0), 2)),
            p.shelf_bin or p.storage_location or "—",
        ]
        for p in parts
    ]
    if format == "xlsx":
        return Response(
            content=export_excel_bytes("Spare Parts Inventory", headers, rows),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="cmrl_spare_parts.xlsx"'},
        )
    if format == "pdf":
        return Response(
            content=export_pdf_bytes("Spare Parts Inventory", headers, rows),
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="cmrl_spare_parts.pdf"'},
        )
    return Response(
        content=export_csv_bytes(headers, rows),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="cmrl_spare_parts.csv"'},
    )


@router.get("", response_model=SparePartListResponse)
def list_spare_parts(
    search: str | None = Query(default=None),
    spare_category_id: int | None = Query(default=None),
    compatible_category: str | None = Query(default=None),
    low_stock_only: bool = Query(default=False),
    reorder_only: bool = Query(default=False),
    include_inactive: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    q = db.query(SparePart).options(
        joinedload(SparePart.category),
        joinedload(SparePart.preferred_vendor),
        joinedload(SparePart.location),
    )
    if not include_inactive:
        q = q.filter(SparePart.is_active.is_(True))
    if spare_category_id:
        q = q.filter(SparePart.spare_category_id == spare_category_id)
    if search:
        term = f"%{search.strip()}%"
        q = q.filter(
            or_(
                SparePart.sku.ilike(term),
                SparePart.name.ilike(term),
                SparePart.part_number.ilike(term),
                SparePart.manufacturer.ilike(term),
                SparePart.barcode.ilike(term),
            )
        )

    parts = q.order_by(SparePart.sku.asc()).all()
    if compatible_category:
        cc = compatible_category.strip().upper()
        parts = [p for p in parts if cc in [c.upper() for c in (p.compatible_categories or [])]]
    if low_stock_only:
        parts = [p for p in parts if p.available_quantity <= p.minimum_stock]
    if reorder_only:
        parts = [p for p in parts if p.available_quantity <= p.reorder_quantity]

    total = len(parts)
    total_pages = max(1, math.ceil(total / page_size))
    paged = parts[(page - 1) * page_size : page * page_size]

    total_valuation = round(sum(p.quantity_on_hand * float(p.unit_cost or 0) for p in parts), 2)
    low_count = sum(1 for p in parts if p.available_quantity <= p.minimum_stock)
    reorder_count = sum(1 for p in parts if p.available_quantity <= p.reorder_quantity)
    total_units = sum(p.quantity_on_hand for p in parts)
    total_reserved = sum(p.reserved_quantity for p in parts)

    return SparePartListResponse(
        items=[_part_to_out(db, p) for p in paged],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        summary={
            "total_skus": total,
            "total_units": total_units,
            "total_reserved": total_reserved,
            "total_valuation": total_valuation,
            "low_stock_count": low_count,
            "reorder_needed_count": reorder_count,
        },
    )


@router.post("", response_model=SparePartOut, status_code=status.HTTP_201_CREATED)
def create_spare_part(
    payload: SparePartCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "STORE_KEEPER")),
):
    cat = db.query(SpareCategory).filter(SpareCategory.id == payload.spare_category_id).first()
    if not cat:
        raise HTTPException(status_code=400, detail="Invalid spare category")
    sku = payload.sku.strip().upper() if payload.sku else generate_spare_sku(db, cat.code)
    if db.query(SparePart).filter(SparePart.sku == sku).first():
        raise HTTPException(status_code=409, detail=f"SKU '{sku}' already exists")
    if payload.barcode and db.query(SparePart).filter(SparePart.barcode == payload.barcode.strip()).first():
        raise HTTPException(status_code=409, detail="Barcode already exists")

    sp = SparePart(
        sku=sku,
        barcode=payload.barcode.strip() if payload.barcode else None,
        name=payload.name.strip(),
        spare_category_id=cat.id,
        manufacturer=payload.manufacturer.strip(),
        part_number=payload.part_number.strip(),
        unit_of_measure=payload.unit_of_measure.strip().upper(),
        unit_cost=payload.unit_cost,
        quantity_on_hand=0,
        reserved_quantity=0,
        minimum_stock=payload.minimum_stock,
        maximum_stock=payload.maximum_stock,
        reorder_quantity=payload.reorder_quantity,
        preferred_vendor_id=payload.preferred_vendor_id,
        location_id=payload.location_id,
        storage_location=payload.storage_location,
        shelf_bin=payload.shelf_bin,
        compatible_categories=[c.strip().upper() for c in payload.compatible_categories],
        compatible_models=[m.strip() for m in payload.compatible_models],
        notes=payload.notes,
        created_by=current_user.id,
    )
    db.add(sp)
    db.flush()

    if payload.quantity_on_hand > 0:
        apply_spare_stock_operation(
            db,
            part=sp,
            transaction_type="STOCK_IN",
            quantity=payload.quantity_on_hand,
            user=current_user,
            unit_cost=payload.unit_cost,
            to_location_id=payload.location_id,
            remarks="Initial spare part opening balance",
        )

    log_audit(db, user=current_user, action="SPARE_PART_CREATED", entity_type="SPARE_PART", entity_id=sku, summary=f"Created spare part {sp.name} ({sku})")
    db.commit()
    ws_manager.broadcast_sync("SPARE_STOCK_UPDATED", {"sku": sku})
    return _part_to_out(db, _load_part(db, sp.id))


@router.put("/{part_id}", response_model=SparePartOut)
def update_spare_part(
    part_id: int,
    payload: SparePartUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "STORE_KEEPER")),
):
    sp = _load_part(db, part_id)
    for field in [
        "barcode", "name", "spare_category_id", "manufacturer", "part_number",
        "unit_of_measure", "unit_cost", "minimum_stock", "maximum_stock",
        "reorder_quantity", "preferred_vendor_id", "location_id", "storage_location",
        "shelf_bin", "compatible_categories", "compatible_models", "is_active", "notes",
    ]:
        val = getattr(payload, field)
        if val is not None:
            setattr(sp, field, val.strip() if isinstance(val, str) else val)

    log_audit(db, user=current_user, action="SPARE_PART_UPDATED", entity_type="SPARE_PART", entity_id=sp.sku, summary=f"Updated spare part {sp.sku}")
    db.commit()
    return _part_to_out(db, _load_part(db, sp.id))


@router.post("/{part_id}/operations", response_model=SpareStockTransactionOut)
def execute_spare_stock_operation(
    part_id: int,
    payload: SpareStockOperationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "STORE_KEEPER", "TECHNICIAN")),
):
    role_name = current_user.role.name.upper()
    if role_name == "TECHNICIAN" and payload.transaction_type not in {"ISSUE", "RETURN", "RESERVE", "RELEASE_RESERVATION"}:
        raise HTTPException(status_code=403, detail="Technicians can only issue, return, or reserve parts for repairs")

    sp = _load_part(db, part_id)
    tx = apply_spare_stock_operation(
        db,
        part=sp,
        transaction_type=payload.transaction_type,
        quantity=payload.quantity,
        user=current_user,
        unit_cost=payload.unit_cost,
        ticket_id=payload.ticket_id,
        asset_id=payload.asset_id,
        from_location_id=payload.from_location_id,
        to_location_id=payload.to_location_id,
        reference_no=payload.reference_no,
        remarks=payload.remarks,
        require_approval=payload.require_approval,
    )
    db.commit()
    ws_manager.broadcast_sync("SPARE_STOCK_UPDATED", {"sku": sp.sku, "transaction_type": payload.transaction_type})
    loaded_tx = (
        db.query(SpareStockTransaction)
        .options(
            joinedload(SpareStockTransaction.spare_part),
            joinedload(SpareStockTransaction.from_location),
            joinedload(SpareStockTransaction.to_location),
            joinedload(SpareStockTransaction.ticket),
            joinedload(SpareStockTransaction.asset),
            joinedload(SpareStockTransaction.performer),
            joinedload(SpareStockTransaction.approver),
        )
        .filter(SpareStockTransaction.id == tx.id)
        .first()
    )
    return _txn_to_out(loaded_tx)


@router.post("/{part_id}/attachments", response_model=SparePartOut)
def upload_spare_attachment(
    part_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN", "STORE_KEEPER")),
):
    sp = _load_part(db, part_id)
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_PART_EXTS:
        raise HTTPException(status_code=400, detail=f"Unsupported file type '{ext}'")
    content = file.file.read()
    if len(content) > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"File exceeds {settings.MAX_UPLOAD_SIZE_MB} MB limit")

    folder = settings.upload_path / "spare_parts"
    folder.mkdir(parents=True, exist_ok=True)
    safe_name = f"{uuid4().hex}{ext}"
    (folder / safe_name).write_bytes(content)
    url = f"/static/uploads/spare_parts/{safe_name}"

    db.add(
        Attachment(
            entity_type="SPARE_PART",
            entity_id=sp.id,
            file_name=file.filename or "part_doc",
            stored_path=url,
            mime_type=file.content_type or "application/octet-stream",
            file_size=len(content),
            uploaded_by=current_user.id,
        )
    )
    db.commit()
    return _part_to_out(db, _load_part(db, sp.id))
