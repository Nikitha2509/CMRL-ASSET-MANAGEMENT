from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session, joinedload

from app.models.asset import Asset
from app.models.enums import LifecycleStage, WarrantyState
from app.services.lifecycle import create_notification, get_setting_int, get_setting_str


def get_warranty_alert_days(db: Session) -> int:
    days = get_setting_int(db, "warranty_alert_days", 30)
    return max(1, min(days, 3650))


def get_warranty_warning_tiers(db: Session) -> list[int]:
    raw = get_setting_str(db, "warranty_warning_tiers", "30,60,90")
    tiers: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit() and int(part) > 0:
            tiers.add(int(part))
    alert_days = get_warranty_alert_days(db)
    tiers.add(alert_days)
    if not tiers:
        tiers = {30, 60, 90}
    return sorted(tiers)


def is_asset_excluded_from_warranty_alerts(asset: Asset) -> bool:
    return bool(
        asset.is_archived
        or asset.status == "RETIRED"
        or asset.lifecycle_stage in {LifecycleStage.RETIRED.value, LifecycleStage.DISPOSED.value, LifecycleStage.LOST.value}
    )


def compute_warranty_state(asset: Asset, today: date | None = None, alert_days: int = 30) -> tuple[str, int | None]:
    today = today or date.today()
    if is_asset_excluded_from_warranty_alerts(asset):
        days_left = (asset.warranty_end - today).days if asset.warranty_end else None
        return WarrantyState.RETIRED.value, days_left
    if asset.warranty_end is None:
        return WarrantyState.MISSING.value, None
    days_left = (asset.warranty_end - today).days
    if days_left < 0:
        return WarrantyState.EXPIRED.value, days_left
    if days_left <= alert_days:
        return WarrantyState.EXPIRING.value, days_left
    return WarrantyState.ACTIVE.value, days_left


def check_single_asset_warranty_notification(db: Session, asset: Asset, today: date | None = None) -> int:
    if is_asset_excluded_from_warranty_alerts(asset) or not asset.warranty_end:
        return 0
    today = today or date.today()
    alert_days = get_warranty_alert_days(db)
    days_left = (asset.warranty_end - today).days

    if days_left < 0:
        n = create_notification(
            db,
            title=f"Warranty Expired: {asset.asset_id}",
            message=f"{asset.name} ({asset.asset_id}) warranty expired on {asset.warranty_end.isoformat()} ({abs(days_left)}d ago).",
            notification_type="WARRANTY_EXPIRED",
            severity="CRITICAL",
            entity_type="ASSET",
            entity_id=asset.asset_id,
            target_role="ADMIN",
            dedup_key=f"WARRANTY_EXPIRED:{asset.asset_id}:{asset.warranty_end.isoformat()}",
        )
        return 1 if n else 0

    if days_left <= alert_days:
        tiers = get_warranty_warning_tiers(db)
        matched_tier = next((t for t in tiers if days_left <= t), alert_days)
        n = create_notification(
            db,
            title=f"Warranty Expiring ({days_left}d): {asset.asset_id}",
            message=f"{asset.name} ({asset.asset_id}) warranty ends on {asset.warranty_end.isoformat()} (within {matched_tier}d window).",
            notification_type="WARRANTY_EXPIRY",
            severity="WARNING",
            entity_type="ASSET",
            entity_id=asset.asset_id,
            target_role="ADMIN",
            dedup_key=f"WARRANTY_EXPIRY:{asset.asset_id}:{asset.warranty_end.isoformat()}:T{matched_tier}",
        )
        return 1 if n else 0

    return 0


def scan_warranty_alerts(db: Session, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    alert_days = get_warranty_alert_days(db)
    tiers = get_warranty_warning_tiers(db)
    max_tier = max([alert_days, *tiers])

    assets = (
        db.query(Asset)
        .options(joinedload(Asset.category), joinedload(Asset.location), joinedload(Asset.vendor))
        .filter(Asset.is_archived.is_(False))
        .all()
    )

    expiring_created = 0
    expired_created = 0
    expiring_assets: list[Asset] = []
    expired_assets: list[Asset] = []

    for a in assets:
        if is_asset_excluded_from_warranty_alerts(a) or not a.warranty_end:
            continue
        days_left = (a.warranty_end - today).days
        if days_left < 0:
            expired_assets.append(a)
            n = create_notification(
                db,
                title=f"Warranty Expired: {a.asset_id}",
                message=f"{a.name} ({a.asset_id}) warranty expired on {a.warranty_end.isoformat()}.",
                notification_type="WARRANTY_EXPIRED",
                severity="CRITICAL",
                entity_type="ASSET",
                entity_id=a.asset_id,
                target_role="ADMIN",
                dedup_key=f"WARRANTY_EXPIRED:{a.asset_id}:{a.warranty_end.isoformat()}",
            )
            if n:
                expired_created += 1
        elif days_left <= max_tier:
            if days_left <= alert_days:
                expiring_assets.append(a)
            matched_tier = next((t for t in tiers if days_left <= t), alert_days)
            n = create_notification(
                db,
                title=f"Warranty Expiring ({days_left}d): {a.asset_id}",
                message=f"{a.name} ({a.asset_id}) warranty expires on {a.warranty_end.isoformat()} ({matched_tier}d alert).",
                notification_type="WARRANTY_EXPIRY",
                severity="WARNING" if days_left > 15 else "CRITICAL",
                entity_type="ASSET",
                entity_id=a.asset_id,
                target_role="ADMIN",
                dedup_key=f"WARRANTY_EXPIRY:{a.asset_id}:{a.warranty_end.isoformat()}:T{matched_tier}",
            )
            if n:
                expiring_created += 1

    return {
        "alert_days": alert_days,
        "warning_tiers": tiers,
        "expiring_count": len(expiring_assets),
        "expired_count": len(expired_assets),
        "expiring_notifications_created": expiring_created,
        "expired_notifications_created": expired_created,
        "total_notifications_created": expiring_created + expired_created,
    }


def build_warranty_summary(db: Session, days: int | None = None, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    alert_days = days if days is not None else get_warranty_alert_days(db)
    tiers = get_warranty_warning_tiers(db)

    assets = (
        db.query(Asset)
        .options(joinedload(Asset.category), joinedload(Asset.location), joinedload(Asset.vendor), joinedload(Asset.department))
        .filter(Asset.is_archived.is_(False))
        .order_by(Asset.warranty_end.asc())
        .all()
    )

    counts = {
        "ACTIVE": 0,
        "EXPIRING": 0,
        "EXPIRED": 0,
        "MISSING": 0,
        "RETIRED": 0,
    }
    tier_counts = {str(t): 0 for t in tiers}
    items = []
    upcoming_renewals = []

    for a in assets:
        state, days_left = compute_warranty_state(a, today=today, alert_days=alert_days)
        counts[state] = counts.get(state, 0) + 1
        if state in {"ACTIVE", "EXPIRING"} and days_left is not None:
            for t in tiers:
                if 0 <= days_left <= t:
                    tier_counts[str(t)] += 1
        row = {
            "id": a.id,
            "asset_id": a.asset_id,
            "name": a.name,
            "category_code": a.category.code if a.category else "",
            "category_name": a.category.name if a.category else "",
            "location_name": a.location.name if a.location else "",
            "department_name": a.department.name if a.department else None,
            "vendor_name": a.vendor.name if a.vendor else None,
            "warranty_provider": a.warranty_provider or (a.vendor.name if a.vendor else None),
            "warranty_type": a.warranty_type,
            "warranty_coverage": a.warranty_coverage,
            "warranty_contact": a.warranty_contact,
            "warranty_claim_number": a.warranty_claim_number,
            "warranty_start": a.warranty_start.isoformat() if a.warranty_start else None,
            "warranty_end": a.warranty_end.isoformat() if a.warranty_end else None,
            "days_remaining": days_left,
            "warranty_state": state,
            "status": a.status,
            "lifecycle_stage": a.lifecycle_stage,
            "purchase_cost": float(a.purchase_cost) if a.purchase_cost is not None else None,
        }
        items.append(row)
        if state in {"EXPIRING", "EXPIRED"}:
            upcoming_renewals.append(row)

    return {
        "alert_days": alert_days,
        "warning_tiers": tiers,
        "counts": counts,
        "tier_counts": tier_counts,
        "upcoming_renewals": upcoming_renewals,
        "items": items,
    }
