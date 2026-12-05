# CMRL ITAM — Setup, Security, Backups & Operations Guide

## 1. Prerequisites
- Python **3.11+** (tested with Python 3.11.9 locally and 3.12 in CI)
- Node.js **20+** & npm **10+**
- Optional (for PostgreSQL mode & backups): PostgreSQL 16 (`pg_dump` / `pg_restore`) or Docker Desktop

## 2. Environment Configuration

Copy `backend/.env.example` to `backend/.env` and customize values before running in staging or production:

```env
APP_NAME="CMRL IT Asset Management & Monitoring System"
APP_ENV="development"

# Option A: PostgreSQL 16 (Recommended for staging/production)
# DATABASE_URL="postgresql+psycopg2://cmrl_admin:cmrl_secure_pass@localhost:5432/cmrl_itam"

# Option B: Local SQLite (Default for local evaluation)
DATABASE_URL="sqlite:///./cmrl_itam.db"

# Required in APP_ENV=production (>= 32 random chars; default placeholders fail startup)
JWT_SECRET_KEY="replace-with-secure-random-hex-secret-in-production"
JWT_ALGORITHM="HS256"
ACCESS_TOKEN_EXPIRE_MINUTES=720

# Login protection & lockout
LOGIN_RATE_LIMIT_IP_MAX=30
LOGIN_RATE_LIMIT_ACCOUNT_MAX=10
LOGIN_RATE_LIMIT_WINDOW_SECONDS=300
ACCOUNT_LOCKOUT_THRESHOLD=5
ACCOUNT_LOCKOUT_MINUTES=15

# Background scheduled checks
AUTO_SCHEDULER_ENABLED=true
ALERT_SCAN_INTERVAL_MINUTES=60
ALERT_SCAN_MAX_RETRIES=2

CORS_ORIGINS="http://localhost:5173,http://127.0.0.1:5173"
AUTO_SEED_DEMO=false
FRONTEND_BASE_URL="http://localhost:5173"
```

Never commit `backend/.env`, generated database files (`*.db`), or secrets to version control.

## 3. Production Security Requirements & Current Limitations

Before deploying outside a trusted local workstation:
1. **Set `APP_ENV=production` and a strong `JWT_SECRET_KEY`** (`openssl rand -hex 32`). Startup refuses insecure defaults when `APP_ENV=production`.
2. **Terminate HTTPS/TLS** at a reverse proxy (Nginx, Caddy, Render, or corporate load balancer) and restrict `CORS_ORIGINS` to exact production origins.
3. **Rotate or disable default seeded demo accounts** (`admin`, `tech`, `tech2`, `store`, `viewer`) and enroll administrative accounts in TOTP MFA under **Settings -> My Account Security**.
4. **Known Security Limitations:**
   - Login rate limiting (`SlidingWindowRateLimiter`) and `OperationalMonitor` counters are stored in-process per worker; multi-worker deployments should run rate limiting and scheduling in a shared store (e.g., Redis) or use 1 backend worker (`--workers 1`) to avoid duplicate scheduled alert scans.
   - `/static/uploads` and `/static/qrcodes` are served via FastAPI `StaticFiles`; sensitive internal documents should not be uploaded without putting authenticated object storage in front of them in enterprise deployments.
   - No formal third-party penetration test or security audit has been performed on this codebase.

## 4. Database Setup & Migrations (Non-Destructive)

Existing databases are **never** overwritten during startup or migrations.

```powershell
cd backend
.\.venv\Scripts\python.exe -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe seed_db.py
```

- `seed_db.py` skips seeding if assets already exist unless `--force` is explicitly passed.
- To use PostgreSQL 16 via Docker Compose:
  ```powershell
  docker compose up -d postgres
  ```
  Then set `DATABASE_URL` in `backend/.env` and run `alembic upgrade head`.

## 5. Backups & Recovery

### What Must Be Backed Up
1. **Database:** Either `backend/cmrl_itam.db` (SQLite) or the PostgreSQL `cmrl_itam` database.
2. **Uploaded & Generated Files:** `backend/storage/uploads/` (asset photos, invoices, warranty contracts, ticket/service attachments) and `backend/storage/qrcodes/` (generated asset QR PNGs).
3. **Environment Configuration (out-of-band / encrypted):** `backend/.env` (`JWT_SECRET_KEY`, `DATABASE_URL`).

### Create a Verified Backup Bundle

```powershell
# SQLite default (safe online backup + storage zip + SHA-256 manifest.json)
.\backend\.venv\Scripts\python.exe scripts\backup_itam.py --output-dir backups

# PostgreSQL example (requires pg_dump on PATH)
.\backend\.venv\Scripts\python.exe scripts\backup_itam.py --output-dir backups --database-url "postgresql+psycopg2://cmrl_admin:cmrl_secure_pass@localhost:5432/cmrl_itam"
```

### Verify & Restore a Backup Bundle

1. **Verify bundle checksums & database integrity without modifying live files:**
   ```powershell
   .\backend\.venv\Scripts\python.exe scripts\restore_itam.py backups\cmrl_backup_YYYYMMDD_HHMMSS --verify-only
   ```
2. **Restore into a clean verification database first** (recommended before overwriting live):
   ```powershell
   .\backend\.venv\Scripts\python.exe scripts\restore_itam.py backups\cmrl_backup_YYYYMMDD_HHMMSS --database-url "sqlite:///./restore_verify.db" --storage-dir backups\verify_storage
   ```
3. **Restore over an existing live database** (requires `--force`; automatically saves a `.pre_restore_<timestamp>` SQLite snapshot before overwriting):
   ```powershell
   .\backend\.venv\Scripts\python.exe scripts\restore_itam.py backups\cmrl_backup_YYYYMMDD_HHMMSS --force
   ```

## 6. Scheduled Checks, Monitoring & Approvals Configuration

- **Automatic Background Alert Scan:** Runs in FastAPI `lifespan` via `asyncio.to_thread` when `AUTO_SCHEDULER_ENABLED=true`. Configurable interval: `alert_scan_interval_minutes` (default `60`, range `1–1440`) in **Settings**. Each attempt and failure is recorded in `scheduled_job_runs` and visible under **Settings -> Recent Alert Scan Jobs** (`GET /api/settings/scheduler-runs`).
- **Health & Readiness Endpoints:**
  - `GET /api/health` — Liveness & DB connectivity check (does not disclose schema tables or secrets).
  - `GET /api/ready` — Verifies core tables (`users`, `roles`, `assets`, `system_settings`) exist before serving traffic.
  - `GET /api/settings/telemetry` (`ADMIN` only) — Operational uptime, 5xx/DB/notification/scheduler failure counters.
- **Approval Thresholds (`system_settings`):**
  - `transfer_approval_threshold_inr` (default `100000`) — Inter-location transfers by non-Admin staff for assets at or above this cost automatically require Admin approval.
  - `procurement_approval_threshold_inr` (default `100000`) — Non-Admin `PROCURED` transitions above this cost require Admin approval.
  - `enforce_budget_dual_control` (default `false`) — When `true`, blocks budget creators from self-approving their own budget plans.
- **Bulk Asset Import:** Accessible to `ADMIN` and `STORE_KEEPER` on **All Assets -> Import CSV/Excel**. Enforces `.csv`/`.xlsx`, 10 MB limit, 500-row batch cap, preview + downloadable error CSV, and confirmation token before commit.

## 7. Running Tests & CI Checks

### Local Test Commands
```powershell
# Backend tests (migrations + RBAC + enhancements + security + scheduler + backup + import)
cd backend
.\.venv\Scripts\python.exe -m pytest -v

# Frontend TypeScript check, unit tests & production build
cd ..\frontend
npm run lint
npm test
npm run build
```

### Continuous Integration (`.github/workflows/ci.yml`)
Every push or PR to `main` validates:
1. Clean-database Alembic migration (`alembic upgrade head` & single head check).
2. Full backend `pytest` suite (`AUTO_SCHEDULER_ENABLED=false`).
3. SQLite backup creation and `--verify-only` restore verification.
4. Frontend `npm run lint` (`tsc --noEmit`), `npm test` (`node --test tests/*.test.mjs`), and `npm run build` (`vite build`).
