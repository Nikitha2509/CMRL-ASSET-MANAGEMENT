import base64
import csv
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import hmac
from io import BytesIO, StringIO
import json
from typing import Any

from fastapi import HTTPException, UploadFile
from openpyxl import load_workbook
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.models.asset import Asset, AssetCategory, StatusHistory
from app.models.core import Department, Location, User, Vendor
from app.models.enums import AssetStatus, LifecycleStage
from app.services.id_generator import generate_asset_id
from app.services.lifecycle import STATUS_TO_LIFECYCLE, log_audit, record_lifecycle_event
from app.services.qr_service import build_qr_payload, ensure_asset_qr_file

MAX_IMPORT_ROWS = 500
ALLOWED_IMPORT_EXTS = {".csv", ".xlsx"}
VALID_IMPORT_STATUSES = {s.value for s in AssetStatus}

IMPORT_TEMPLATE_HEADERS = [
    "name",
    "category_code",
    "manufacturer",
    "model",
    "serial_number",
    "location_code",
    "department_code",
    "vendor_code",
    "purchase_date",
    "purchase_cost",
    "warranty_start",
    "warranty_end",
    "warranty_provider",
    "status",
    "assigned_to_name",
    "description",
    "remarks",
]

IMPORT_TEMPLATE_SAMPLE = [
    "HP ProBook 440 G10",
    "LAP",
    "HP",
    "ProBook 440 G10",
    "CMRL-SN-IMP-001",
    "HQ-2F-STR",
    "IT",
    "VND-HPE",
    "2026-01-15",
    "88000",
    "2026-01-15",
    "2029-01-14",
    "HP Care Pack",
    "IN_STORE",
    "IT STOCK",
    "RAM: 16GB | Disk: 512GB NVMe | Processor: i7",
    "Bulk import batch sample",
]


def _parse_date(val: Any) -> date | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    raw = str(val).strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unrecognized date '{raw}' (expected YYYY-MM-DD)")


def _parse_decimal(val: Any) -> Decimal | None:
    if val is None or str(val).strip() == "":
        return None
    cleaned = str(val).strip().replace(",", "").replace("₹", "")
    try:
        d = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid numeric amount '{val}'") from exc
    if d < 0:
        raise ValueError("Cost cannot be negative")
    return d.quantize(Decimal("0.01"))


def _read_tabular_upload(upload: UploadFile) -> tuple[str, list[dict[str, Any]]]:
    filename = upload.filename or "import.csv"
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_IMPORT_EXTS:
        raise HTTPException(status_code=400, detail="Only .csv and .xlsx files are supported for asset import")

    raw = upload.file.read()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if len(raw) == 0:
        raise HTTPException(status_code=400, detail="Uploaded import file is empty")
    if len(raw) > max_bytes:
        raise HTTPException(status_code=400, detail=f"Import file exceeds {settings.MAX_UPLOAD_SIZE_MB} MB limit")

    rows: list[dict[str, Any]] = []
    if ext == ".csv":
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        reader = csv.DictReader(StringIO(text))
        if not reader.fieldnames:
            raise HTTPException(status_code=400, detail="CSV file is missing header row")
        norm_headers = [h.strip().lower().replace(" ", "_") for h in reader.fieldnames]
        for idx, row in enumerate(reader, start=2):
            if idx - 1 > MAX_IMPORT_ROWS:
                raise HTTPException(status_code=400, detail=f"Import exceeds maximum {MAX_IMPORT_ROWS} rows per batch")
            normalized = {
                norm_headers[i]: (list(row.values())[i] if i < len(row) else None)
                for i in range(len(norm_headers))
                if norm_headers[i]
            }
            if any(str(v or "").strip() for v in normalized.values()):
                normalized["_row_number"] = idx
                rows.append(normalized)
    else:
        wb = load_workbook(BytesIO(raw), read_only=True, data_only=True)
        try:
            ws = wb.active
            all_rows = list(ws.iter_rows(values_only=True))
        finally:
            wb.close()
        if len(all_rows) < 2:
            raise HTTPException(status_code=400, detail="Excel file must contain a header row and at least one data row")
        norm_headers = [str(h or "").strip().lower().replace(" ", "_") for h in all_rows[0]]
        for idx, raw_row in enumerate(all_rows[1:], start=2):
            if idx - 1 > MAX_IMPORT_ROWS:
                raise HTTPException(status_code=400, detail=f"Import exceeds maximum {MAX_IMPORT_ROWS} rows per batch")
            normalized = {
                norm_headers[i]: (raw_row[i] if i < len(raw_row) else None)
                for i in range(len(norm_headers))
                if norm_headers[i]
            }
            if any(str(v or "").strip() for v in normalized.values()):
                normalized["_row_number"] = idx
                rows.append(normalized)

    if not rows:
        raise HTTPException(status_code=400, detail="No non-empty asset rows found in uploaded file")
    return filename, rows


def _sign_import_payload(payload_obj: dict[str, Any]) -> str:
    serialized = json.dumps(payload_obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    sig = hmac.new(settings.JWT_SECRET_KEY.encode("utf-8"), serialized, hashlib.sha256).hexdigest()
    body_b64 = base64.urlsafe_b64encode(serialized).decode("ascii")
    return f"{body_b64}.{sig}"


def verify_import_token(token: str, expected_user_id: int) -> dict[str, Any]:
    try:
        body_b64, sig = token.split(".", 1)
        serialized = base64.urlsafe_b64decode(body_b64.encode("ascii"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid import confirmation token") from exc

    expected_sig = hmac.new(settings.JWT_SECRET_KEY.encode("utf-8"), serialized, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_sig, sig):
        raise HTTPException(status_code=400, detail="Import confirmation token signature invalid")

    data = json.loads(serialized.decode("utf-8"))
    if int(data.get("user_id", -1)) != expected_user_id:
        raise HTTPException(status_code=403, detail="Import confirmation token belongs to another user")
    if int(data.get("expires_at", 0)) < int(datetime.now(timezone.utc).timestamp()):
        raise HTTPException(status_code=400, detail="Import preview expired. Please re-upload and preview again.")
    return data


def preview_asset_import(db: Session, upload: UploadFile, current_user: User) -> dict[str, Any]:
    filename, raw_rows = _read_tabular_upload(upload)

    cats = {c.code.upper(): c for c in db.query(AssetCategory).filter(AssetCategory.is_active.is_(True)).all()}
    locs = {l.location_code.upper(): l for l in db.query(Location).filter(Location.is_active.is_(True)).all()}
    depts = {d.code.upper(): d for d in db.query(Department).filter(Department.is_active.is_(True)).all()}
    vendors = {v.code.upper(): v for v in db.query(Vendor).filter(Vendor.is_active.is_(True)).all()}
    existing_serials = {
        s[0].strip().upper()
        for s in db.query(Asset.serial_number).all()
        if s[0]
    }
    seen_file_serials: set[str] = set()

    preview_rows: list[dict[str, Any]] = []
    valid_payloads: list[dict[str, Any]] = []
    error_rows_for_csv: list[list[Any]] = []
    warning_count = 0

    for row in raw_rows:
        row_num = int(row.get("_row_number", 0))
        errs: list[str] = []
        warns: list[str] = []

        name = str(row.get("name") or "").strip()
        cat_code = str(row.get("category_code") or "").strip().upper()
        mfg = str(row.get("manufacturer") or "").strip()
        model = str(row.get("model") or "").strip()
        sn = str(row.get("serial_number") or "").strip()
        loc_code = str(row.get("location_code") or "").strip().upper()
        dept_code = str(row.get("department_code") or "").strip().upper()
        vnd_code = str(row.get("vendor_code") or "").strip().upper()
        status_val = str(row.get("status") or "IN_STORE").strip().upper()
        assigned_to = str(row.get("assigned_to_name") or "").strip() or None
        warranty_provider = str(row.get("warranty_provider") or "").strip() or None
        description = str(row.get("description") or "").strip() or None
        remarks = str(row.get("remarks") or "").strip() or None

        if len(name) < 2:
            errs.append("Missing or invalid asset name")
        if not cat_code or cat_code not in cats:
            errs.append(f"Unknown category_code '{cat_code}'")
        if not mfg:
            errs.append("Missing manufacturer")
        if not model:
            errs.append("Missing model")
        if not sn:
            errs.append("Missing serial_number")
        else:
            sn_norm = sn.upper()
            if sn_norm in existing_serials:
                errs.append(f"Duplicate serial_number '{sn}' already exists in database")
            elif sn_norm in seen_file_serials:
                errs.append(f"Duplicate serial_number '{sn}' appears multiple times in file")
            seen_file_serials.add(sn_norm)

        if not loc_code or loc_code not in locs:
            errs.append(f"Unknown location_code '{loc_code}'")
        if dept_code and dept_code not in depts:
            errs.append(f"Unknown department_code '{dept_code}'")
        if vnd_code and vnd_code not in vendors:
            errs.append(f"Unknown vendor_code '{vnd_code}'")
        if status_val not in VALID_IMPORT_STATUSES:
            errs.append(f"Invalid status '{status_val}'")

        p_date = w_start = w_end = None
        p_cost = None
        try:
            p_date = _parse_date(row.get("purchase_date"))
        except ValueError as exc:
            errs.append(str(exc))
        try:
            w_start = _parse_date(row.get("warranty_start"))
        except ValueError as exc:
            errs.append(str(exc))
        try:
            w_end = _parse_date(row.get("warranty_end"))
        except ValueError as exc:
            errs.append(str(exc))
        if w_start and w_end and w_end < w_start:
            errs.append("warranty_end cannot be earlier than warranty_start")
        try:
            p_cost = _parse_decimal(row.get("purchase_cost"))
        except ValueError as exc:
            errs.append(str(exc))

        if status_val == "WORKING" and not assigned_to:
            warns.append("WORKING asset has no assigned_to_name")
        if not w_end and status_val != "RETIRED":
            warns.append("Missing warranty_end date")
        if warns:
            warning_count += 1

        is_valid = len(errs) == 0
        if is_valid:
            valid_payloads.append(
                {
                    "name": name,
                    "category_id": cats[cat_code].id,
                    "category_code": cat_code,
                    "manufacturer": mfg,
                    "model": model,
                    "serial_number": sn,
                    "location_id": locs[loc_code].id,
                    "location_name": locs[loc_code].name,
                    "department_id": depts[dept_code].id if dept_code else None,
                    "vendor_id": vendors[vnd_code].id if vnd_code else None,
                    "purchase_date": p_date.isoformat() if p_date else None,
                    "purchase_cost": str(p_cost) if p_cost is not None else None,
                    "warranty_start": w_start.isoformat() if w_start else None,
                    "warranty_end": w_end.isoformat() if w_end else None,
                    "warranty_provider": warranty_provider,
                    "status": status_val,
                    "assigned_to_name": assigned_to,
                    "description": description,
                    "remarks": remarks,
                }
            )
        else:
            error_rows_for_csv.append([row_num, sn or "—", name or "—", "; ".join(errs)])

        preview_rows.append(
            {
                "row_number": row_num,
                "name": name,
                "category_code": cat_code,
                "serial_number": sn,
                "location_code": loc_code,
                "status": status_val,
                "valid": is_valid,
                "errors": errs,
                "warnings": warns,
            }
        )

    err_csv = ""
    if error_rows_for_csv:
        buf = StringIO()
        writer = csv.writer(buf)
        writer.writerow(["row_number", "serial_number", "name", "errors"])
        writer.writerows(error_rows_for_csv)
        err_csv = buf.getvalue()

    confirm_token = None
    if valid_payloads:
        confirm_token = _sign_import_payload(
            {
                "user_id": current_user.id,
                "filename": filename,
                "expires_at": int(datetime.now(timezone.utc).timestamp()) + 1800,
                "rows": valid_payloads,
            }
        )

    return {
        "filename": filename,
        "total_rows": len(preview_rows),
        "valid_count": len(valid_payloads),
        "error_count": len(error_rows_for_csv),
        "warning_count": warning_count,
        "confirm_token": confirm_token,
        "error_report_csv": err_csv,
        "rows": preview_rows,
    }


def commit_asset_import(db: Session, confirm_token: str, current_user: User) -> dict[str, Any]:
    batch = verify_import_token(confirm_token, current_user.id)
    rows: list[dict[str, Any]] = batch.get("rows") or []
    filename = str(batch.get("filename") or "import")
    if not rows:
        raise HTTPException(status_code=400, detail="No valid rows in import confirmation token")

    existing_serials = {
        s[0].strip().upper()
        for s in db.query(Asset.serial_number).all()
        if s[0]
    }
    created_ids: list[str] = []

    for item in rows:
        sn = item["serial_number"].strip()
        if sn.upper() in existing_serials:
            raise HTTPException(
                status_code=409,
                detail=f"Import aborted: serial number '{sn}' already exists in database. Re-run preview.",
            )
        existing_serials.add(sn.upper())

        cat_code = item["category_code"]
        aid = generate_asset_id(db, cat_code)
        qr_url = ensure_asset_qr_file(aid, cat_code)
        status_val = item["status"]
        lc_stage = STATUS_TO_LIFECYCLE.get(status_val, LifecycleStage.IN_STORE.value)

        asset = Asset(
            asset_id=aid,
            name=item["name"],
            category_id=item["category_id"],
            manufacturer=item["manufacturer"],
            model=item["model"],
            serial_number=sn,
            purchase_date=date.fromisoformat(item["purchase_date"]) if item.get("purchase_date") else None,
            purchase_cost=Decimal(item["purchase_cost"]) if item.get("purchase_cost") else None,
            warranty_start=date.fromisoformat(item["warranty_start"]) if item.get("warranty_start") else None,
            warranty_end=date.fromisoformat(item["warranty_end"]) if item.get("warranty_end") else None,
            warranty_provider=item.get("warranty_provider"),
            vendor_id=item.get("vendor_id"),
            location_id=item["location_id"],
            department_id=item.get("department_id"),
            assigned_to_name=item.get("assigned_to_name"),
            status=status_val,
            lifecycle_stage=lc_stage,
            description=item.get("description"),
            remarks=item.get("remarks") or f"Imported via {filename}",
            qr_code_data=build_qr_payload(aid),
            qr_image_path=qr_url,
            created_by=current_user.id,
        )
        db.add(asset)
        db.flush()

        db.add(
            StatusHistory(
                asset_id=asset.id,
                previous_status=None,
                new_status=status_val,
                changed_by=current_user.id,
                remarks=f"Bulk imported from {filename}",
            )
        )
        record_lifecycle_event(
            db,
            asset=asset,
            previous_stage=None,
            new_stage=lc_stage,
            user=current_user,
            approved_by=current_user,
            approval_status="COMPLETED",
            remarks=f"Bulk imported from {filename}",
        )
        created_ids.append(aid)

    log_audit(
        db,
        user=current_user,
        action="BULK_ASSET_IMPORT",
        entity_type="ASSET",
        entity_id=created_ids[0] if created_ids else "BATCH",
        summary=f"Imported {len(created_ids)} assets from {filename}",
        details={"filename": filename, "imported_count": len(created_ids), "asset_ids": created_ids},
    )
    db.commit()
    return {"imported_count": len(created_ids), "asset_ids": created_ids}


def run_data_quality_checks(db: Session) -> dict[str, Any]:
    assets = (
        db.query(Asset)
        .options(joinedload(Asset.location), joinedload(Asset.department))
        .filter(Asset.is_archived.is_(False))
        .order_by(Asset.asset_id.asc())
        .all()
    )

    serial_counts: dict[str, int] = {}
    for a in assets:
        if a.serial_number:
            key = a.serial_number.strip().upper()
            serial_counts[key] = serial_counts.get(key, 0) + 1

    issues: list[dict[str, Any]] = []
    summary = {
        "total_assets_scanned": len(assets),
        "assets_with_issues": 0,
        "missing_serial_number": 0,
        "duplicate_serial_number": 0,
        "invalid_warranty_dates": 0,
        "missing_warranty_dates": 0,
        "missing_owner_on_working": 0,
        "lifecycle_status_mismatch": 0,
        "missing_department_or_cost": 0,
    }

    for a in assets:
        asset_issues: list[str] = []
        sn = (a.serial_number or "").strip()
        if not sn or sn.upper() in {"NA", "N/A", "NONE", "UNKNOWN"}:
            asset_issues.append("Missing or placeholder serial number")
            summary["missing_serial_number"] += 1
        elif serial_counts.get(sn.upper(), 0) > 1:
            asset_issues.append(f"Duplicate serial number '{sn}'")
            summary["duplicate_serial_number"] += 1

        if a.warranty_start and a.warranty_end and a.warranty_end < a.warranty_start:
            asset_issues.append("Warranty end date is earlier than start date")
            summary["invalid_warranty_dates"] += 1
        elif not a.warranty_end and a.status != AssetStatus.RETIRED.value:
            asset_issues.append("Missing warranty end date")
            summary["missing_warranty_dates"] += 1

        if a.status == AssetStatus.WORKING.value and not (a.assigned_to_name or "").strip():
            asset_issues.append("Working asset has no assigned custodian/owner")
            summary["missing_owner_on_working"] += 1

        expected_stage = STATUS_TO_LIFECYCLE.get(a.status)
        if a.status == AssetStatus.RETIRED.value and a.lifecycle_stage not in {
            LifecycleStage.RETIRED.value,
            LifecycleStage.DISPOSED.value,
            LifecycleStage.LOST.value,
        }:
            asset_issues.append(f"Retired asset has active lifecycle stage '{a.lifecycle_stage}'")
            summary["lifecycle_status_mismatch"] += 1
        elif expected_stage and a.status != AssetStatus.RETIRED.value and a.lifecycle_stage == LifecycleStage.DISPOSED.value:
            asset_issues.append(f"Disposed asset still marked as status '{a.status}'")
            summary["lifecycle_status_mismatch"] += 1

        if a.department_id is None or a.purchase_cost is None:
            asset_issues.append("Missing department or purchase cost")
            summary["missing_department_or_cost"] += 1

        if asset_issues:
            summary["assets_with_issues"] += 1
            issues.append(
                {
                    "asset_id": a.asset_id,
                    "name": a.name,
                    "location_name": a.location.name if a.location else "Unknown",
                    "status": a.status,
                    "issues": asset_issues,
                }
            )

    return {"summary": summary, "items": issues}
