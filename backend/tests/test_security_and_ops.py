import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

os.environ["AUTO_SEED_DEMO"] = "false"
os.environ["AUTO_SCHEDULER_ENABLED"] = "false"

from app.core.config import Settings  # noqa: E402
from app.core.database import Base, get_db  # noqa: E402
from app.core.observability import redact_sensitive  # noqa: E402
from app.core.rate_limit import login_rate_limiter  # noqa: E402
from app.core.security import generate_totp_code  # noqa: E402
from app.main import app  # noqa: E402
from app.services.seed import seed_demo_data  # noqa: E402

TEST_DB_PATH = BACKEND_DIR / "test_security_ops.db"


@pytest.fixture(scope="module")
def client():
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()
    login_rate_limiter.reset()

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
    login_rate_limiter.reset()
    test_engine.dispose()
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()


def _login_res(client: TestClient, username: str, password: str, **extra):
    return client.post("/api/auth/login", json={"username": username, "password": password, **extra})


def test_security_headers_health_ready_and_log_redaction(client: TestClient):
    h = client.get("/api/health")
    assert h.status_code == 200
    body = h.json()
    assert body["status"] == "healthy"
    assert body["database_connected"] is True
    assert "tables" not in body
    assert h.headers.get("X-Content-Type-Options") == "nosniff"
    assert h.headers.get("X-Frame-Options") == "DENY"
    assert h.headers.get("X-Request-ID")

    ready = client.get("/api/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"

    redacted = redact_sensitive({"username": "admin", "password": "secret", "nested": {"jwt_token": "abc", "otp_code": "123456"}})
    assert redacted["password"] == "[REDACTED]"
    assert redacted["nested"]["jwt_token"] == "[REDACTED]"
    assert redacted["nested"]["otp_code"] == "[REDACTED]"
    assert redacted["username"] == "admin"

    with pytest.raises(RuntimeError):
        Settings(APP_ENV="production", JWT_SECRET_KEY="dev-only-secret-override-via-env").validate_production_security()


def test_telemetry_and_notification_ownership_authz(client: TestClient):
    admin_token = _login_res(client, "admin", "CmrlAdmin@2026").json()["access_token"]
    viewer_token = _login_res(client, "viewer", "CmrlViewer@2026").json()["access_token"]
    admin_h = {"Authorization": f"Bearer {admin_token}"}
    viewer_h = {"Authorization": f"Bearer {viewer_token}"}

    assert client.get("/api/settings/telemetry", headers=viewer_h).status_code == 403
    tel = client.get("/api/settings/telemetry", headers=admin_h)
    assert tel.status_code == 200
    assert tel.json()["database_connected"] is True

    # Viewer should not be able to mark an ADMIN-only notification as read
    admin_notifs = client.get("/api/notifications", headers=admin_h).json()["items"]
    viewer_ids = {n["id"] for n in client.get("/api/notifications", headers=viewer_h).json()["items"]}
    admin_only = next((n for n in admin_notifs if n["id"] not in viewer_ids), None)
    assert admin_only is not None
    deny_read = client.post(f"/api/notifications/{admin_only['id']}/read", headers=viewer_h)
    assert deny_read.status_code == 403


def test_password_change_revocation_lockout_and_mfa(client: TestClient):
    admin_token = _login_res(client, "admin", "CmrlAdmin@2026").json()["access_token"]
    admin_h = {"Authorization": f"Bearer {admin_token}"}

    roles = client.get("/api/master/roles", headers=admin_h).json()
    tech_role = next(r for r in roles if r["name"] == "TECHNICIAN")

    # Create a dedicated test user
    created = client.post(
        "/api/users",
        headers=admin_h,
        json={
            "employee_id": "CMRL-EMP-9101",
            "full_name": "Security Test User",
            "username": "sec_tester",
            "email": "sec_tester@cmrl-itam.local",
            "password": "InitUser@2026",
            "role_id": tech_role["id"],
        },
    )
    assert created.status_code == 201, created.text
    uid = created.json()["id"]

    # Login and verify auth cache header
    l1 = _login_res(client, "sec_tester", "InitUser@2026")
    assert l1.status_code == 200
    assert l1.headers.get("Cache-Control") == "no-store"
    tok1 = l1.json()["access_token"]
    h1 = {"Authorization": f"Bearer {tok1}"}

    # Change password -> old token must be revoked, new token works
    weak = client.post(
        "/api/auth/change-password",
        headers=h1,
        json={"current_password": "InitUser@2026", "new_password": "weak"},
    )
    assert weak.status_code in (400, 422)

    chg = client.post(
        "/api/auth/change-password",
        headers=h1,
        json={"current_password": "InitUser@2026", "new_password": "BetterUser@2026"},
    )
    assert chg.status_code == 200
    tok2 = chg.json()["access_token"]
    h2 = {"Authorization": f"Bearer {tok2}"}

    assert client.get("/api/auth/me", headers=h1).status_code == 401
    assert client.get("/api/auth/me", headers=h2).status_code == 200

    # Logout revokes tok2
    assert client.post("/api/auth/logout", headers=h2).status_code == 200
    assert client.get("/api/auth/me", headers=h2).status_code == 401

    # Account lockout after 5 bad passwords, then Admin unlock
    login_rate_limiter.reset()
    for _ in range(5):
        r = _login_res(client, "sec_tester", "WrongPass@999")
        assert r.status_code == 401
    locked = _login_res(client, "sec_tester", "BetterUser@2026")
    assert locked.status_code == 423

    assert client.post(f"/api/users/{uid}/unlock", headers=admin_h).status_code == 200
    login_rate_limiter.reset()
    unlocked = _login_res(client, "sec_tester", "BetterUser@2026")
    assert unlocked.status_code == 200
    h3 = {"Authorization": f"Bearer {unlocked.json()['access_token']}"}

    # Optional TOTP MFA flow
    setup = client.post("/api/auth/mfa/setup", headers=h3)
    assert setup.status_code == 200
    secret = setup.json()["secret"]
    code = generate_totp_code(secret)
    en = client.post("/api/auth/mfa/enable", headers=h3, json={"secret": secret, "otp_code": code})
    assert en.status_code == 200
    assert en.json()["mfa_enabled"] is True

    # Login without OTP rejected with X-MFA-Required
    no_otp = _login_res(client, "sec_tester", "BetterUser@2026")
    assert no_otp.status_code == 401
    assert no_otp.headers.get("X-MFA-Required") == "true"

    with_otp = _login_res(client, "sec_tester", "BetterUser@2026", otp_code=generate_totp_code(secret))
    assert with_otp.status_code == 200
    h4 = {"Authorization": f"Bearer {with_otp.json()['access_token']}"}

    # Disable MFA
    dis = client.post("/api/auth/mfa/disable", headers=h4, json={"password": "BetterUser@2026"})
    assert dis.status_code == 200
    assert dis.json()["mfa_enabled"] is False

    # Admin password reset sets must_change_password and revokes h4
    rst = client.post(
        f"/api/users/{uid}/reset-password",
        headers=admin_h,
        json={"new_password": "TempReset@2026", "require_change": True},
    )
    assert rst.status_code == 200
    assert rst.json()["must_change_password"] is True
    assert client.get("/api/auth/me", headers=h4).status_code == 401


def test_login_rate_limiting(client: TestClient):
    login_rate_limiter.reset()
    try:
        for _ in range(10):
            r = _login_res(client, "nonexistent_rate_user", "BadPass@123")
            assert r.status_code == 401
        throttled = _login_res(client, "nonexistent_rate_user", "BadPass@123")
        assert throttled.status_code == 429
        assert throttled.headers.get("Retry-After")
    finally:
        login_rate_limiter.reset()


def test_scheduler_retry_failure_tracking_and_interval(tmp_path: Path, client: TestClient):
    from app.core.observability import monitor
    from app.models.core import ScheduledJobRun, SystemSetting
    from app.services.scheduler import execute_scheduled_alert_scan, get_scan_interval_seconds

    db_path = tmp_path / "sched_test.db"
    eng = create_engine(f"sqlite:///{db_path.as_posix()}", connect_args={"check_same_thread": False})
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    Base.metadata.create_all(bind=eng)
    db = SessionFactory()
    seed_demo_data(db, force=True)
    interval_row = db.query(SystemSetting).filter(SystemSetting.key == "alert_scan_interval_minutes").first()
    assert interval_row is not None
    interval_row.value = "15"
    db.commit()
    assert get_scan_interval_seconds(db) == 15 * 60
    db.close()

    # Transient failure on attempt 1 -> succeeds on attempt 2 without sleeping
    calls = {"n": 0}

    def flaky_scan(_db):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("Transient lock")
        return {"alerts_generated": 3}

    res = execute_scheduled_alert_scan(
        session_factory=SessionFactory,
        trigger_type="SCHEDULED",
        max_retries=2,
        scan_fn=flaky_scan,
        sleep_fn=lambda _s: None,
        broadcast=False,
    )
    assert res["status"] == "SUCCESS"
    assert res["attempt_count"] == 2
    assert res["alerts_generated"] == 3

    # Permanent failure exhausts retries -> FAILED row persisted and monitor incremented
    before_failures = monitor.snapshot()["scheduler_failure_count"]

    def always_fail(_db):
        raise ValueError("Database unavailable")

    fail_res = execute_scheduled_alert_scan(
        session_factory=SessionFactory,
        trigger_type="SCHEDULED",
        max_retries=1,
        scan_fn=always_fail,
        sleep_fn=lambda _s: None,
        broadcast=False,
    )
    assert fail_res["status"] == "FAILED"
    assert fail_res["attempt_count"] == 2
    assert monitor.snapshot()["scheduler_failure_count"] >= before_failures + 2

    check_db = SessionFactory()
    runs = check_db.query(ScheduledJobRun).order_by(ScheduledJobRun.id.asc()).all()
    assert len(runs) == 2
    assert runs[0].status == "SUCCESS"
    assert runs[1].status == "FAILED"
    assert "ValueError" in (runs[1].error_message or "")
    check_db.close()
    eng.dispose()

    # Verify manual scan via API records scheduler run visible to ADMIN
    admin_token = _login_res(client, "admin", "CmrlAdmin@2026").json()["access_token"]
    admin_h = {"Authorization": f"Bearer {admin_token}"}
    assert client.post("/api/notifications/scan-alerts", headers=admin_h).status_code == 200
    job_runs = client.get("/api/settings/scheduler-runs", headers=admin_h)
    assert job_runs.status_code == 200
    assert any(r["trigger_type"] == "MANUAL" and r["status"] == "SUCCESS" for r in job_runs.json())


def test_sqlite_backup_verify_and_restore(tmp_path: Path):
    import sqlite3

    repo_scripts = BACKEND_DIR.parent / "scripts"
    sys.path.insert(0, str(repo_scripts))
    from backup_itam import create_backup  # noqa: E402
    from restore_itam import restore_backup, verify_backup  # noqa: E402

    src_db = tmp_path / "source.db"
    with sqlite3.connect(str(src_db)) as conn:
        conn.execute("CREATE TABLE assets_check (id INTEGER PRIMARY KEY, code TEXT);")
        conn.execute("INSERT INTO assets_check (code) VALUES ('CMRL-LAPTOP-001');")
        conn.commit()

    storage_src = tmp_path / "storage_src"
    (storage_src / "uploads").mkdir(parents=True)
    (storage_src / "uploads" / "doc.txt").write_text("CMRL warranty PDF stub", encoding="utf-8")

    backup_dir = tmp_path / "backups"
    bundle = create_backup(
        output_dir=backup_dir,
        database_url=f"sqlite:///{src_db.as_posix()}",
        storage_dir=storage_src,
    )
    manifest = verify_backup(bundle)
    assert manifest["artifacts"]["database"]["dialect"] == "sqlite"

    # Restore refuses to overwrite existing DB unless force=True
    existing_target = tmp_path / "target.db"
    existing_target.write_text("existing", encoding="utf-8")
    with pytest.raises(FileExistsError):
        restore_backup(
            bundle,
            database_url=f"sqlite:///{existing_target.as_posix()}",
            storage_dir=tmp_path / "storage_dst",
            force=False,
        )

    # Restore to fresh DB + storage and verify contents
    clean_target = tmp_path / "clean_target.db"
    storage_dst = tmp_path / "storage_dst"
    out = restore_backup(
        bundle,
        database_url=f"sqlite:///{clean_target.as_posix()}",
        storage_dir=storage_dst,
        force=False,
    )
    assert out["verified"] is True
    assert out["restored"] is True
    with sqlite3.connect(str(clean_target)) as conn:
        row = conn.execute("SELECT code FROM assets_check;").fetchone()
        assert row == ("CMRL-LAPTOP-001",)
    assert (storage_dst / "uploads" / "doc.txt").read_text(encoding="utf-8") == "CMRL warranty PDF stub"


def test_bulk_csv_xlsx_import_validation_commit_and_data_quality(client: TestClient):
    from io import BytesIO
    from openpyxl import Workbook

    store_h = {"Authorization": f"Bearer {_login_res(client, 'store', 'CmrlStore@2026').json()['access_token']}"}
    viewer_h = {"Authorization": f"Bearer {_login_res(client, 'viewer', 'CmrlViewer@2026').json()['access_token']}"}
    admin_h = {"Authorization": f"Bearer {_login_res(client, 'admin', 'CmrlAdmin@2026').json()['access_token']}"}

    # Viewer cannot preview or download import template
    assert client.get("/api/assets/import/template", headers=viewer_h).status_code == 403
    tmpl = client.get("/api/assets/import/template", headers=store_h)
    assert tmpl.status_code == 200
    assert b"serial_number" in tmpl.content

    # Reject unsupported file extension
    bad_ext = client.post(
        "/api/assets/import/preview",
        headers=store_h,
        files={"file": ("assets.txt", BytesIO(b"hello"), "text/plain")},
    )
    assert bad_ext.status_code == 400

    # CSV with 1 valid row and 2 invalid rows (unknown location + inverted warranty dates)
    csv_body = (
        "name,category_code,manufacturer,model,serial_number,location_code,department_code,vendor_code,purchase_date,purchase_cost,warranty_start,warranty_end,status,assigned_to_name\n"
        "Imported EliteBook 840,LAP,HP,EliteBook 840 G10,SN-IMP-VALID-1,HQ-2F-STR,IT,VND-HPE,2026-01-10,92000,2026-01-10,2029-01-09,IN_STORE,IT STOCK\n"
        "Bad Location Asset,LAP,HP,ProBook,SN-IMP-BAD-1,NO-SUCH-LOC,IT,VND-HPE,2026-01-10,70000,2026-01-10,2027-01-09,IN_STORE,\n"
        "Inverted Warranty Asset,LAP,Dell,Latitude,SN-IMP-BAD-2,HQ-2F-STR,IT,VND-DEL,2026-01-10,70000,2027-01-10,2026-01-09,IN_STORE,\n"
    ).encode("utf-8")

    prev = client.post(
        "/api/assets/import/preview",
        headers=store_h,
        files={"file": ("batch.csv", BytesIO(csv_body), "text/csv")},
    )
    assert prev.status_code == 200, prev.text
    pdata = prev.json()
    assert pdata["total_rows"] == 3
    assert pdata["valid_count"] == 1
    assert pdata["error_count"] == 2
    assert "SN-IMP-BAD-1" in pdata["error_report_csv"]
    assert pdata["confirm_token"]

    # Commit the previewed batch (only the 1 valid row is imported)
    comm = client.post(
        "/api/assets/import/commit",
        headers=store_h,
        json={"confirm_token": pdata["confirm_token"]},
    )
    assert comm.status_code == 201, comm.text
    assert comm.json()["imported_count"] == 1
    imported_aid = comm.json()["asset_ids"][0]

    # Re-previewing same CSV now detects duplicate serial in DB
    dup_prev = client.post(
        "/api/assets/import/preview",
        headers=store_h,
        files={"file": ("batch.csv", BytesIO(csv_body), "text/csv")},
    )
    assert dup_prev.status_code == 200
    assert dup_prev.json()["valid_count"] == 0
    assert dup_prev.json()["error_count"] == 3

    # Verify XLSX preview works too
    wb = Workbook()
    ws = wb.active
    ws.append(["name", "category_code", "manufacturer", "model", "serial_number", "location_code", "status"])
    ws.append(["XLSX Spare Switch", "SW", "Cisco", "C9200L", "SN-XLSX-9001", "HQ-2F-STR", "IN_STORE"])
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    xprev = client.post(
        "/api/assets/import/preview",
        headers=store_h,
        files={"file": ("batch.xlsx", buf, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert xprev.status_code == 200
    assert xprev.json()["valid_count"] == 1

    # Audit log contains BULK_ASSET_IMPORT and data-quality endpoint works
    logs = client.get("/api/settings/audit-logs", headers=admin_h).json()
    assert any(l["action"] == "BULK_ASSET_IMPORT" for l in logs)

    dq = client.get("/api/assets/data-quality", headers=viewer_h)
    assert dq.status_code == 200
    assert dq.json()["summary"]["total_assets_scanned"] >= 20
    assert imported_aid


def test_approval_thresholds_rejection_reasons_and_budget_dual_control(client: TestClient):
    admin_h = {"Authorization": f"Bearer {_login_res(client, 'admin', 'CmrlAdmin@2026').json()['access_token']}"}
    store_h = {"Authorization": f"Bearer {_login_res(client, 'store', 'CmrlStore@2026').json()['access_token']}"}

    # 1. High-value transfer (CMRL-LAPTOP-019 >= 100,000 INR) forces PENDING even if require_approval=False
    locs = client.get("/api/locations", headers=store_h).json()
    target_loc = next(l for l in locs if l["location_code"] == "HQ-5F-OPS")
    mov = client.post(
        "/api/movements",
        headers=store_h,
        json={
            "asset_code_or_id": "CMRL-LAPTOP-019",
            "to_location_id": target_loc["id"],
            "reason": "Reallocation test",
            "require_approval": False,
        },
    )
    assert mov.status_code == 201, mov.text
    assert mov.json()["approval_status"] == "PENDING"
    mov_id = mov.json()["id"]

    # Rejection requires non-empty reason
    bad_rej = client.post(f"/api/movements/{mov_id}/decision", headers=admin_h, json={"action": "REJECT", "remarks": ""})
    assert bad_rej.status_code == 400
    good_rej = client.post(
        f"/api/movements/{mov_id}/decision",
        headers=admin_h,
        json={"action": "REJECT", "remarks": "Executive authorization pending"},
    )
    assert good_rej.status_code == 200
    assert good_rej.json()["approval_status"] == "REJECTED"
    assert good_rej.json()["decision_reason"] == "Executive authorization pending"

    # 2. High-value procurement transition queues Admin approval
    cats = client.get("/api/master/categories", headers=store_h).json()
    srv_id = next(c for c in cats if c["code"] == "SRV")["id"]
    str_id = next(l for l in locs if l["location_code"] == "HQ-2F-STR")["id"]
    hv_asset = client.post(
        "/api/assets",
        headers=store_h,
        json={
            "name": "High-Value Blade Server",
            "category_id": srv_id,
            "manufacturer": "HPE",
            "model": "ProLiant DL380",
            "serial_number": "SN-HV-PROC-1",
            "location_id": str_id,
            "lifecycle_stage": "PROCUREMENT_REQUESTED",
            "purchase_cost": 450000,
        },
    ).json()
    proc = client.post(
        f"/api/lifecycle/assets/{hv_asset['asset_id']}/transition",
        headers=store_h,
        json={"new_stage": "PROCURED", "remarks": "Vendor PO issued"},
    )
    assert proc.status_code == 200
    assert proc.json()["status"] == "PENDING_APPROVAL"
    proc_ev_id = proc.json()["event"]["id"]
    assert client.post(f"/api/lifecycle/requests/{proc_ev_id}/decision", headers=admin_h, json={"action": "APPROVE"}).status_code == 200

    # 3. Budget reject with reason & dual-control check
    bgt = client.post(
        "/api/budgets",
        headers=admin_h,
        json={"title": "Dual Control Budget", "fiscal_year": 2028, "period_type": "ANNUAL", "planned_procurement_budget": 500000},
    ).json()
    bid = bgt["id"]
    assert client.put("/api/settings", headers=admin_h, json={"settings": {"enforce_budget_dual_control": "true"}}).status_code == 200
    try:
        self_app = client.post(f"/api/budgets/{bid}/approve", headers=admin_h)
        assert self_app.status_code == 403
        rej_bgt = client.post(f"/api/budgets/{bid}/reject", headers=admin_h, json={"reason": "Capex deferred to Q3"})
        assert rej_bgt.status_code == 200
        assert rej_bgt.json()["status"] == "REJECTED"
        assert rej_bgt.json()["decision_reason"] == "Capex deferred to Q3"
    finally:
        client.put("/api/settings", headers=admin_h, json={"settings": {"enforce_budget_dual_control": "false"}})


