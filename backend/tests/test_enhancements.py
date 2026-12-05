import os
import sys
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

os.environ["AUTO_SEED_DEMO"] = "false"
os.environ["AUTO_SCHEDULER_ENABLED"] = "false"

from app.core.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services.seed import seed_demo_data  # noqa: E402

TEST_DB_PATH = BACKEND_DIR / "test_enhancements.db"


@pytest.fixture(scope="module")
def client():
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()

    test_engine = create_engine(f"sqlite:///{TEST_DB_PATH.as_posix()}", connect_args={"check_same_thread": False})
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    db = TestingSessionLocal()
    seed_demo_data(db, force=True)
    db.close()

    def override_get_db():
        s = TestingSessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    test_engine.dispose()
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_service_history_crud_attachments_and_exports(client: TestClient):
    tech_h = _login(client, "tech", "CmrlTech@2026")
    admin_h = _login(client, "admin", "CmrlAdmin@2026")
    viewer_h = _login(client, "viewer", "CmrlViewer@2026")

    # Viewer cannot create service event
    deny = client.post(
        "/api/service-history",
        headers=viewer_h,
        json={
            "asset_code_or_id": "CMRL-LAPTOP-001",
            "event_type": "INSPECTION",
            "title": "Unauthorized inspection",
        },
    )
    assert deny.status_code == 403

    # Create service event
    res = client.post(
        "/api/service-history",
        headers=tech_h,
        json={
            "asset_code_or_id": "CMRL-LAPTOP-001",
            "event_type": "PREVENTIVE_MAINTENANCE",
            "title": "Annual Thermal Paste & Fan Cleaning",
            "description": "Cleaned cooling fan and replaced thermal compound",
            "findings": "Dust buildup on heatsink",
            "actions_performed": "Cleaned fan blades and applied thermal paste",
            "next_service_date": (date.today() + timedelta(days=90)).isoformat(),
            "work_result": "COMPLETED",
            "labor_cost": 1200,
            "parts_cost": 300,
            "downtime_minutes": 45,
        },
    )
    assert res.status_code == 201, res.text
    ev = res.json()
    assert ev["service_number"].startswith("CMRL-SRV-")
    assert float(ev["total_cost"]) == 1500.0
    ev_id = ev["id"]

    # Update service event
    upd = client.put(
        f"/api/service-history/{ev_id}",
        headers=tech_h,
        json={"labor_cost": 1500, "findings": "Updated thermal readings nominal"},
    )
    assert upd.status_code == 200
    assert float(upd.json()["total_cost"]) == 1800.0

    # Upload attachment
    att = client.post(
        f"/api/service-history/{ev_id}/attachments",
        headers=tech_h,
        files={"file": ("inspection_report.txt", BytesIO(b"Thermal test OK"), "text/plain")},
    )
    assert att.status_code == 200
    assert len(att.json()["attachments"]) == 1
    assert att.json()["attachments"][0]["file_name"] == "inspection_report.txt"

    # Asset service history + integrated Asset Journey
    hist = client.get("/api/service-history/assets/CMRL-LAPTOP-001", headers=viewer_h)
    assert hist.status_code == 200
    assert hist.json()["summary"]["total_events"] >= 1

    detail = client.get("/api/assets/CMRL-LAPTOP-001/detail", headers=viewer_h)
    assert detail.status_code == 200
    assert any(j["event_type"] == "SERVICE" for j in detail.json()["journey"])

    # Exports (CSV, XLSX, PDF)
    for fmt, magic in [("csv", None), ("xlsx", b"PK"), ("pdf", b"%PDF")]:
        exp = client.get(f"/api/service-history/export?format={fmt}", headers=viewer_h)
        assert exp.status_code == 200
        if magic:
            assert exp.content.startswith(magic)

    # Archive requires ADMIN
    assert client.delete(f"/api/service-history/{ev_id}", headers=tech_h).status_code == 403
    assert client.delete(f"/api/service-history/{ev_id}", headers=admin_h).status_code == 200


def test_ticket_update_creates_service_record_and_deducts_spares(client: TestClient):
    admin_h = _login(client, "admin", "CmrlAdmin@2026")
    tech_h = _login(client, "tech", "CmrlTech@2026")

    spares = client.get("/api/spare-parts", headers=tech_h).json()["items"]
    nvme = next(s for s in spares if s["sku"] == "CMRL-SPR-STR-0002")
    qty_before = nvme["quantity_on_hand"]

    tkt = client.post(
        "/api/tickets",
        headers=admin_h,
        json={
            "asset_code_or_id": "CMRL-LAPTOP-004",
            "fault_category": "Storage Array",
            "description": "Workstation NVMe drive SMART failure",
            "priority": "HIGH",
        },
    )
    assert tkt.status_code == 201, tkt.text
    tnum = tkt.json()["ticket_number"]
    tid = tkt.json()["id"]

    upd = client.post(
        f"/api/tickets/{tnum}/update",
        headers=tech_h,
        json={
            "status": "RESOLVED",
            "repair_notes": "Replaced faulty NVMe SSD and restored OS image",
            "labor_cost": 1000,
            "downtime_minutes": 90,
            "parts_used": [{"spare_part_id": nvme["id"], "quantity": 1}],
        },
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["asset_status"] == "WORKING"

    # Verify service event linked to ticket with auto parts + labor cost
    srv_list = client.get(f"/api/service-history?ticket_id={tid}", headers=tech_h).json()
    assert srv_list["total"] == 1
    srv = srv_list["items"][0]
    assert srv["ticket_number"] == tnum
    assert float(srv["parts_cost"]) == float(nvme["unit_cost"])
    assert float(srv["total_cost"]) == 1000.0 + float(nvme["unit_cost"])

    # Verify spare stock deducted
    spares_after = client.get("/api/spare-parts", headers=tech_h).json()["items"]
    nvme_after = next(s for s in spares_after if s["id"] == nvme["id"])
    assert nvme_after["quantity_on_hand"] == qty_before - 1


def test_warranty_configurable_alert_days_boundaries_and_deduplication(client: TestClient):
    admin_h = _login(client, "admin", "CmrlAdmin@2026")
    store_h = _login(client, "store", "CmrlStore@2026")

    cats = client.get("/api/master/categories", headers=admin_h).json()
    locs = client.get("/api/locations", headers=admin_h).json()
    lap_id = next(c for c in cats if c["code"] == "LAP")["id"]
    str_id = next(l for l in locs if l["location_code"] == "HQ-2F-STR")["id"]

    # Register asset expiring in 45 days (outside 30d default, inside 60d custom setting)
    exp45 = client.post(
        "/api/assets",
        headers=store_h,
        json={
            "name": "Boundary Test Laptop 45d",
            "category_id": lap_id,
            "manufacturer": "Dell",
            "model": "Latitude 5440",
            "serial_number": "SN-WARR-45D",
            "location_id": str_id,
            "warranty_start": (date.today() - timedelta(days=320)).isoformat(),
            "warranty_end": (date.today() + timedelta(days=45)).isoformat(),
            "warranty_provider": "Dell ProSupport",
            "warranty_type": "OEM_ONSITE",
        },
    )
    assert exp45.status_code == 201, exp45.text
    assert exp45.json()["warranty_state"] == "ACTIVE"

    # Register an active asset whose warranty already expired 10 days ago
    expired_asset = client.post(
        "/api/assets",
        headers=store_h,
        json={
            "name": "Expired Warranty Test Laptop",
            "category_id": lap_id,
            "manufacturer": "Dell",
            "model": "Latitude 5440",
            "serial_number": "SN-WARR-EXP10",
            "location_id": str_id,
            "warranty_start": (date.today() - timedelta(days=375)).isoformat(),
            "warranty_end": (date.today() - timedelta(days=10)).isoformat(),
            "warranty_provider": "Dell ProSupport",
            "warranty_type": "OEM_ONSITE",
        },
    )
    assert expired_asset.status_code == 201, expired_asset.text
    assert expired_asset.json()["warranty_state"] == "EXPIRED"

    # Update warranty_alert_days to 60 -> asset becomes EXPIRING
    assert client.put("/api/settings", headers=admin_h, json={"settings": {"warranty_alert_days": "60"}}).status_code == 200
    refreshed = client.get(f"/api/assets/{exp45.json()['asset_id']}", headers=admin_h).json()
    assert refreshed["warranty_state"] == "EXPIRING"

    # Dashboard uses configured 60d window
    dash = client.get("/api/dashboard/monitor", headers=admin_h).json()
    assert dash["counters"]["warranty_alert_days"] == 60

    # Warranty expiry endpoint filters & counts
    w_res = client.get("/api/assets/warranty-expiry", headers=admin_h)
    assert w_res.status_code == 200
    assert w_res.json()["alert_days"] == 60
    assert w_res.json()["counts"]["EXPIRED"] >= 1
    assert w_res.json()["counts"]["EXPIRING"] >= 1

    # Retired asset should report RETIRED warranty state and never trigger alerts
    ret_asset = client.post(
        "/api/assets",
        headers=store_h,
        json={
            "name": "Retired Warranty Skip Laptop",
            "category_id": lap_id,
            "manufacturer": "HP",
            "model": "ProBook",
            "serial_number": "SN-WARR-RET",
            "location_id": str_id,
        },
    ).json()
    client.post(
        f"/api/assets/{ret_asset['asset_id']}/status",
        headers=admin_h,
        json={"new_status": "RETIRED", "remarks": "Retired prior to warranty scan"},
    )
    client.put(
        f"/api/assets/{ret_asset['asset_id']}/warranty",
        headers=admin_h,
        json={"warranty_end": (date.today() + timedelta(days=5)).isoformat()},
    )
    assert client.get(f"/api/assets/{ret_asset['asset_id']}", headers=admin_h).json()["warranty_state"] == "RETIRED"

    # Run warranty scan twice -> second scan should deduplicate and create 0 new alerts
    s1 = client.post("/api/notifications/scan-warranty", headers=admin_h).json()
    assert s1["total_notifications_created"] >= 1
    s2 = client.post("/api/notifications/scan-warranty", headers=admin_h).json()
    assert s2["total_notifications_created"] == 0

    # Verify retired asset got no warranty alert
    notifs = client.get("/api/notifications", headers=admin_h).json()["items"]
    assert all(
        not (n["entity_id"] == ret_asset["asset_id"] and n["notification_type"] in {"WARRANTY_EXPIRY", "WARRANTY_EXPIRED"})
        for n in notifs
    )

    # Restore default 30d
    client.put("/api/settings", headers=admin_h, json={"settings": {"warranty_alert_days": "30"}})


def test_lifecycle_transitions_approvals_disposal_guards_and_certificate(client: TestClient):
    admin_h = _login(client, "admin", "CmrlAdmin@2026")
    store_h = _login(client, "store", "CmrlStore@2026")

    cats = client.get("/api/master/categories", headers=store_h).json()
    locs = client.get("/api/locations", headers=store_h).json()
    pc_id = next(c for c in cats if c["code"] == "PC")["id"]
    str_id = next(l for l in locs if l["location_code"] == "HQ-2F-STR")["id"]

    # Register in PLANNED stage
    created = client.post(
        "/api/assets",
        headers=store_h,
        json={
            "name": "Lifecycle Guard Workstation",
            "category_id": pc_id,
            "manufacturer": "Dell",
            "model": "OptiPlex 7010",
            "serial_number": "SN-LC-9001",
            "location_id": str_id,
            "lifecycle_stage": "PLANNED",
            "purchase_cost": 75000,
        },
    ).json()
    aid = created["asset_id"]
    assert created["lifecycle_stage"] == "PLANNED"

    # Invalid transition PLANNED -> DISPOSED blocked
    bad = client.post(
        f"/api/lifecycle/assets/{aid}/transition",
        headers=admin_h,
        json={"new_stage": "DISPOSED", "remarks": "Skipping steps"},
    )
    assert bad.status_code == 400

    # Valid procurement progression: PLANNED -> PROCUREMENT_REQUESTED -> PROCURED -> RECEIVED -> IN_STORE -> WORKING
    for st in ["PROCUREMENT_REQUESTED", "PROCURED", "RECEIVED", "IN_STORE", "WORKING"]:
        tr = client.post(
            f"/api/lifecycle/assets/{aid}/transition",
            headers=admin_h,
            json={"new_stage": st, "remarks": f"Stage moved to {st}", "purchase_order_ref": "CMRL-PO-TEST-1"},
        )
        assert tr.status_code == 200, tr.text

    # Terminal stage requires remarks
    no_rem = client.post(
        f"/api/lifecycle/assets/{aid}/transition",
        headers=admin_h,
        json={"new_stage": "RETIRED", "remarks": ""},
    )
    assert no_rem.status_code == 400

    # Store keeper requesting RETIRED queues approval for ADMIN
    req_ret = client.post(
        f"/api/lifecycle/assets/{aid}/transition",
        headers=store_h,
        json={"new_stage": "RETIRED", "remarks": "Motherboard failure beyond economical repair"},
    )
    assert req_ret.status_code == 200
    assert req_ret.json()["status"] == "PENDING_APPROVAL"
    req_id = req_ret.json()["event"]["id"]

    # Non-admin cannot approve
    assert client.post(f"/api/lifecycle/requests/{req_id}/decision", headers=store_h, json={"action": "APPROVE"}).status_code == 403

    # Admin approves retirement
    app_ret = client.post(f"/api/lifecycle/requests/{req_id}/decision", headers=admin_h, json={"action": "APPROVE"})
    assert app_ret.status_code == 200
    assert app_ret.json()["asset"]["lifecycle_stage"] == "RETIRED"

    # Update disposal checklist and transition RETIRED -> DISPOSED
    chk = client.put(
        f"/api/lifecycle/assets/{aid}/disposal-checklist",
        headers=admin_h,
        json={
            "disposal_checklist": {
                "data_sanitization_wipe": True,
                "storage_media_destroyed": True,
                "accessories_recovered": True,
                "qr_tag_decommissioned": True,
                "ewaste_vendor_verified": True,
                "finance_writeoff_cleared": True,
            },
            "disposal_method": "CERTIFIED_EWASTE_RECYCLER",
            "disposal_vendor": "GreenTech E-Waste Chennai",
            "final_disposition_ref": "EWASTE-CERT-2026-88",
        },
    )
    assert chk.status_code == 200

    disp = client.post(
        f"/api/lifecycle/assets/{aid}/transition",
        headers=admin_h,
        json={"new_stage": "DISPOSED", "remarks": "Handed over to certified e-waste recycler"},
    )
    assert disp.status_code == 200
    assert disp.json()["asset"]["lifecycle_stage"] == "DISPOSED"

    # Prevent accidental return of DISPOSED asset via inventory or lifecycle
    inv_ret = client.post(
        "/api/inventory/issue-return",
        headers=store_h,
        json={"asset_code_or_id": aid, "action": "RETURN", "target_location_id": str_id},
    )
    assert inv_ret.status_code == 400
    revive = client.post(
        f"/api/lifecycle/assets/{aid}/transition",
        headers=admin_h,
        json={"new_stage": "IN_STORE", "remarks": "Try revive"},
    )
    assert revive.status_code == 400

    # Disposition certificate PDF & JSON
    cert_json = client.get(f"/api/lifecycle/assets/{aid}/disposition-certificate", headers=admin_h)
    assert cert_json.status_code == 200
    assert cert_json.json()["final_disposition_ref"] == "EWASTE-CERT-2026-88"
    cert_pdf = client.get(f"/api/lifecycle/assets/{aid}/disposition-certificate?format=pdf", headers=admin_h)
    assert cert_pdf.status_code == 200
    assert cert_pdf.content.startswith(b"%PDF")


def test_spare_parts_operations_negative_stock_guard_and_alerts(client: TestClient):
    store_h = _login(client, "store", "CmrlStore@2026")
    admin_h = _login(client, "admin", "CmrlAdmin@2026")

    cats = client.get("/api/spare-parts/categories", headers=store_h).json()
    sc_id = cats[0]["id"]

    # Create new spare part with qty 3, min_stock 2, reorder 3
    sp_res = client.post(
        "/api/spare-parts",
        headers=store_h,
        json={
            "name": "Test Redundant Fan Module",
            "spare_category_id": sc_id,
            "manufacturer": "Delta",
            "part_number": "DLT-FAN-40MM",
            "unit_of_measure": "PCS",
            "unit_cost": 2500,
            "quantity_on_hand": 3,
            "minimum_stock": 2,
            "reorder_quantity": 3,
            "compatible_categories": ["SW"],
        },
    )
    assert sp_res.status_code == 201, sp_res.text
    sp = sp_res.json()
    pid = sp["id"]

    # Issue 5 -> blocked (negative stock guard)
    neg = client.post(
        f"/api/spare-parts/{pid}/operations",
        headers=store_h,
        json={"transaction_type": "ISSUE", "quantity": 5, "remarks": "Over-issue test"},
    )
    assert neg.status_code == 400

    # Issue 1 -> available becomes 2 (<= minimum_stock=2 -> low-stock notification)
    iss = client.post(
        f"/api/spare-parts/{pid}/operations",
        headers=store_h,
        json={"transaction_type": "ISSUE", "quantity": 1, "remarks": "Issued 1 fan"},
    )
    assert iss.status_code == 200
    assert iss.json()["quantity_after"] == 2

    # Return 2 -> on-hand becomes 4
    ret = client.post(
        f"/api/spare-parts/{pid}/operations",
        headers=store_h,
        json={"transaction_type": "RETURN", "quantity": 2, "remarks": "Returned unused fans"},
    )
    assert ret.status_code == 200
    assert ret.json()["quantity_after"] == 4

    # Adjustment -10 -> blocked (negative stock guard)
    bad_adj = client.post(
        f"/api/spare-parts/{pid}/operations",
        headers=store_h,
        json={"transaction_type": "ADJUSTMENT", "quantity": -10, "remarks": "Bad audit"},
    )
    assert bad_adj.status_code == 400

    # Store keeper SCRAP requires admin approval
    scrap_req = client.post(
        f"/api/spare-parts/{pid}/operations",
        headers=store_h,
        json={"transaction_type": "SCRAP", "quantity": 1, "remarks": "Damaged in bin"},
    )
    assert scrap_req.status_code == 200
    assert scrap_req.json()["approval_status"] == "PENDING"

    # Admin approves scrap -> quantity becomes 3
    app_scrap = client.post(
        f"/api/spare-parts/transactions/{scrap_req.json()['id']}/decision",
        headers=admin_h,
        json={"action": "APPROVE"},
    )
    assert app_scrap.status_code == 200
    assert app_scrap.json()["quantity_after"] == 3

    # Verify low-stock notification was created
    notifs = client.get("/api/notifications", headers=admin_h).json()["items"]
    assert any(n["entity_id"] == sp["sku"] and n["notification_type"] == "LOW_STOCK" for n in notifs)


def test_budget_forecasting_and_replacement_analysis(client: TestClient):
    admin_h = _login(client, "admin", "CmrlAdmin@2026")
    tech_h = _login(client, "tech", "CmrlTech@2026")
    viewer_h = _login(client, "viewer", "CmrlViewer@2026")

    # Technician cannot create budget plan (ADMIN or FINANCE only)
    deny_bgt = client.post(
        "/api/budgets",
        headers=tech_h,
        json={"title": "Unauthorized Budget", "fiscal_year": 2027, "period_type": "ANNUAL"},
    )
    assert deny_bgt.status_code == 403

    # Create and approve a budget plan
    bgt = client.post(
        "/api/budgets",
        headers=admin_h,
        json={
            "title": "Test FY2027 Infra Forecast",
            "fiscal_year": 2027,
            "period_type": "ANNUAL",
            "planned_procurement_budget": 1000000,
            "maintenance_budget": 200000,
            "replacement_budget": 500000,
            "spare_parts_budget": 100000,
            "warranty_renewal_budget": 100000,
            "inflation_rate_pct": 10,
            "growth_rate_pct": 5,
        },
    )
    assert bgt.status_code == 201, bgt.text
    pid = bgt.json()["id"]
    assert bgt.json()["metrics"]["total_planned"] == 1900000.0
    assert len(bgt.json()["metrics"]["multi_year_forecast"]) == 4

    app_bgt = client.post(f"/api/budgets/{pid}/approve", headers=admin_h)
    assert app_bgt.status_code == 200
    assert app_bgt.json()["status"] == "APPROVED"

    # Create revision v2
    rev = client.post(f"/api/budgets/{pid}/revise", headers=admin_h)
    assert rev.status_code == 201
    assert rev.json()["version"] == 2

    # Replacement cost estimation: test threshold rules before & after crossing cost/downtime thresholds
    repl_before = client.get("/api/replacement/assets/CMRL-LAPTOP-017", headers=viewer_h)
    assert repl_before.status_code == 200
    assert repl_before.json()["priority"] in {"NONE", "LOW"}

    # Add major repair crossing 60% ratio and 72h downtime thresholds
    client.post(
        "/api/service-history",
        headers=admin_h,
        json={
            "asset_code_or_id": "CMRL-LAPTOP-017",
            "event_type": "REPAIR",
            "title": "Major Motherboard & Display Overhaul",
            "labor_cost": 15000,
            "parts_cost": 75000,
            "downtime_minutes": 4800,
            "is_unplanned": True,
        },
    )

    repl = client.get("/api/replacement/assets/CMRL-LAPTOP-017", headers=viewer_h)
    assert repl.status_code == 200
    rdata = repl.json()
    assert rdata["priority"] in {"HIGH", "CRITICAL"}
    assert rdata["recommendation"] in {"REPLACE_NOW", "PLAN_REPLACEMENT"}
    rule_codes = {r["code"] for r in rdata["triggered_rules"]}
    assert "CUMULATIVE_COST_RATIO" in rule_codes
    assert "EXCESSIVE_DOWNTIME" in rule_codes

    # Override replacement cost and check ratio recalculation
    ovr = client.put(
        "/api/replacement/assets/CMRL-LAPTOP-017/override",
        headers=admin_h,
        json={"replacement_cost_override": 50000, "useful_life_years": 3},
    )
    assert ovr.status_code == 200
    assert ovr.json()["current_replacement_cost"] == 50000.0
    assert ovr.json()["has_cost_override"] is True

    # Trigger one-click replacement requisition
    req = client.post(
        "/api/replacement/assets/CMRL-LAPTOP-017/requisition",
        headers=admin_h,
        json={"remarks": "Approved for immediate laptop replacement"},
    )
    assert req.status_code == 200
    assert "REQ-REPL-CMRL-LAPTOP-017" == req.json()["requisition_number"]

    # New shared report types preview & PDF/Excel exports
    for rtype in [
        "service_history",
        "inspection_schedules",
        "lifecycle_disposal",
        "spare_parts_inventory",
        "spare_parts_usage",
        "maintenance_cost",
        "budget_forecast",
        "replacement_candidates",
        "expenditure_summary",
        "maintenance_downtime",
    ]:
        prev = client.get(f"/api/reports/preview?report_type={rtype}", headers=viewer_h)
        assert prev.status_code == 200, f"Preview failed for {rtype}"

    for url in [
        "/api/budgets/export?format=xlsx",
        "/api/replacement/export?format=pdf",
        "/api/spare-parts/export?format=csv",
        "/api/lifecycle/export?format=pdf",
    ]:
        r = client.get(url, headers=viewer_h)
        assert r.status_code == 200


def test_role_tab_login_validation(client: TestClient):
    valid_cases = [
        ("viewer", "CmrlViewer@2026", "USER", "VIEWER"),
        ("store", "CmrlStore@2026", "STORE_KEEPER", "STORE_KEEPER"),
        ("tech", "CmrlTech@2026", "TECHNICIAN", "TECHNICIAN"),
        ("admin", "CmrlAdmin@2026", "ADMIN", "ADMIN"),
    ]
    for username, password, expected_tab, actual_role in valid_cases:
        res = client.post(
            "/api/auth/login",
            json={"username": username, "password": password, "expected_role": expected_tab},
        )
        assert res.status_code == 200, f"Expected 200 for {username} on tab {expected_tab}"
        body = res.json()
        assert body.get("access_token")
        assert body["user"]["role"]["name"] == actual_role

    mismatch_cases = [
        ("viewer", "CmrlViewer@2026", "ADMIN"),
        ("tech", "CmrlTech@2026", "ADMIN"),
        ("store", "CmrlStore@2026", "TECHNICIAN"),
        ("admin", "CmrlAdmin@2026", "USER"),
    ]
    for username, password, wrong_tab in mismatch_cases:
        res = client.post(
            "/api/auth/login",
            json={"username": username, "password": password, "expected_role": wrong_tab},
        )
        assert res.status_code == 403, f"Expected 403 for {username} on tab {wrong_tab}"
        assert "access_token" not in res.json()

    bad_pw = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "WrongPassword!", "expected_role": "ADMIN"},
    )
    assert bad_pw.status_code == 401

