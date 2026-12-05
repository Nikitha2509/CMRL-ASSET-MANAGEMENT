# CMRL Nandanam Head Office — IT Asset Management & Monitoring System (CMRL ITAM)

> **Prototype & Scope Notice:** This application is an internal IT Asset Management & Monitoring prototype scoped for **Chennai Metro Rail Limited (CMRL) Head Office (MetroS, Anna Salai, Nandanam, Chennai)**. It includes security, scheduling, backup, import, approval, and CI improvements, **but has not undergone formal external penetration testing or a production security certification audit**, and is not connected to live corporate SSO, SMTP/SMS gateways, or ERP systems.

## Implemented Capabilities

- **Role-Validated Authentication & Account Security:**
  - Four-tab role-validated login (`User`, `Store Keeper`, `Technician`, `Admin`) backed by JWT (`HS256`), `bcrypt` password hashing, and server-side RBAC (`ADMIN`, `TECHNICIAN`, `STORE_KEEPER`, `FINANCE`, `VIEWER`).
  - Sliding-window IP & per-account login rate limiting (`429`) and automatic temporary account lockout after repeated invalid attempts (`423`), with Admin unlock (`POST /api/users/{id}/unlock`).
  - Password strength validation, self-service password change (`POST /api/auth/change-password`), Admin password reset with forced change flag (`POST /api/users/{id}/reset-password`), single-session token revocation (`POST /api/auth/logout`), all-session revocation (`POST /api/auth/logout-all` via `token_version`), and optional TOTP two-factor authentication (`/api/auth/mfa/*`).
  - Security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Cache-Control: no-store` on auth routes) and production `JWT_SECRET_KEY` startup validation when `APP_ENV=production`.
- **Monitoring, Health Checks & Background Alert Scheduler:**
  - Structured JSON logging (`X-Request-ID`, latency, status, automatic redaction of passwords/tokens/OTP secrets).
  - `/api/health` (minimal DB + Alembic status without schema disclosure), `/api/ready`, and Admin-only `/api/settings/telemetry` + `/api/settings/scheduler-runs`.
  - Non-blocking background alert scheduler (`app/services/scheduler.py`) running on a configurable interval (`alert_scan_interval_minutes`) with retry logic, deduplicated notifications, failure counters, and persisted `scheduled_job_runs` history, plus manual trigger (`POST /api/notifications/scan-alerts`).
- **Asset Register, QR Labels, Bulk CSV/Excel Import & Data Quality:**
  - Seeded with 20 official CMRL laptop records (`CMRL-LAPTOP-001`–`020`) and auto-generated `CMRL-IT-<CATEGORY>-<NNNN>` IDs for newly registered equipment, PNG QR codes, and QR Scanner (`/scanner`).
  - Controlled two-step bulk `.csv`/`.xlsx` import (`POST /api/assets/import/preview` -> signed batch `confirm_token` -> `POST /api/assets/import/commit`) with duplicate/date/reference validation, bounded size/rows (10 MB, 500 rows), downloadable error report CSV, and `BULK_ASSET_IMPORT` audit records.
  - Active asset data-quality audit (`GET /api/assets/data-quality`) checking missing/duplicate serials, warranty date consistency, missing custodians, and status/lifecycle mismatches.
- **Controlled Lifecycle, Service History, Warranty, Spares, Approvals & Budgets:**
  - 12-stage procurement-to-disposal lifecycle (`PLANNED` -> `DISPOSED`/`LOST`), disposal checklists, and PDF Disposition Certificates.
  - Service History (`CMRL-SRV-NNNN`), automatic ticket-to-service-record linking, configurable warranty warning windows (`warranty_alert_days`), and spare parts SKU tracking (`CMRL-SPR-...`).
  - Approval workflows with requester/approver timestamps and required rejection reasons across high-value asset transfers (`transfer_approval_threshold_inr`), high-value procurement/retirement/disposal (`procurement_approval_threshold_inr`), spare stock adjustments, and budget plans (with optional `enforce_budget_dual_control` and `POST /api/budgets/{id}/reject`).
- **Reports, Accessibility & Backup Scripts:**
  - 19 report types exportable to CSV, Excel (`.xlsx`), and PDF (`.pdf`).
  - Keyboard-accessible modals (`Escape` + `role="dialog"` + `aria-modal`), skip-to-content link, `focus-visible` outlines, `aria-live` alert counts, and responsive layouts.
  - Cross-platform `scripts/backup_itam.py` and `scripts/restore_itam.py` supporting SQLite online backup, PostgreSQL `pg_dump`/`pg_restore`, storage zipping, SHA-256 verification, and safe pre-restore snapshots.

## Proposed / Future Work (Not Currently Implemented)

- Enterprise SSO / LDAP / Active Directory authentication bridge.
- External SMTP email and SMS gateway delivery (currently local in-app notifications + WebSocket broadcasts only).
- External Prometheus/OpenTelemetry metrics collector, SIEM log shipping, and horizontal multi-worker distributed locking for scheduled jobs.
- Formal third-party penetration testing and production security certification.

## Technology Stack

- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, Lucide Icons, Recharts, React Router, Axios, `qrcode.react`, `html5-qrcode`
- **Backend:** Python 3.11+, FastAPI, SQLAlchemy 2.0 ORM, Alembic migrations, PyJWT, bcrypt, openpyxl, reportlab, WebSockets
- **Database:** PostgreSQL 16 (production / Docker configuration) with zero-config local SQLite (`backend/cmrl_itam.db`) for development.

## Local Development Demo Accounts

> Provided strictly for local development and evaluation. Change or disable default accounts before any shared or staging deployment.

| Role | Username | Password | Login Tab |
|---|---|---|---|
| **ADMIN** | `admin` | `CmrlAdmin@2026` | Admin |
| **TECHNICIAN** | `tech` / `tech2` | `CmrlTech@2026` | Technician |
| **STORE KEEPER** | `store` | `CmrlStore@2026` | Store Keeper |
| **VIEWER / MGMT** | `viewer` | `CmrlViewer@2026` | User |

## Quick Start & Verification

See [SETUP.md](./SETUP.md) for environment variables, PostgreSQL setup, backup/restore procedures, security requirements, and CI commands.

```powershell
# Backend tests & migrations
cd backend
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m pytest -v

# Frontend checks & unit tests
cd ..\frontend
npm run lint
npm test
npm run build
```
