#!/usr/bin/env python3
"""Safe backup tool for CMRL ITAM database (SQLite or PostgreSQL) and uploaded storage."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import zipfile


REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolve_sqlite_path(database_url: str) -> Path:
    raw = database_url.split("sqlite:///", 1)[1]
    p = Path(raw.lstrip("/")) if os.name == "nt" and raw.startswith("/") and len(raw) > 2 and raw[2] == ":" else Path(raw)
    if not p.is_absolute():
        p = (BACKEND_DIR / p).resolve()
    return p


def _normalize_pg_url(database_url: str) -> str:
    if database_url.startswith("postgresql+psycopg2://"):
        return "postgresql://" + database_url[len("postgresql+psycopg2://") :]
    if database_url.startswith("postgres://"):
        return "postgresql://" + database_url[len("postgres://") :]
    return database_url


def create_backup(
    output_dir: Path,
    database_url: str | None = None,
    storage_dir: Path | None = None,
) -> Path:
    db_url = (database_url or os.getenv("DATABASE_URL") or f"sqlite:///{(BACKEND_DIR / 'cmrl_itam.db').as_posix()}").strip()
    storage = storage_dir or (BACKEND_DIR / "storage")

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    bundle_dir = output_dir / f"cmrl_backup_{timestamp}"
    bundle_dir.mkdir(parents=True, exist_ok=True)

    artifacts: dict[str, dict[str, str | int]] = {}
    if db_url.startswith("sqlite"):
        src_db = _resolve_sqlite_path(db_url)
        if not src_db.exists():
            raise FileNotFoundError(f"SQLite database not found at {src_db}")
        dst_db = bundle_dir / "database.sqlite"
        with sqlite3.connect(str(src_db)) as src_conn, sqlite3.connect(str(dst_db)) as dst_conn:
            src_conn.backup(dst_conn)
        artifacts["database"] = {
            "dialect": "sqlite",
            "file": dst_db.name,
            "size_bytes": dst_db.stat().st_size,
            "sha256": sha256_file(dst_db),
        }
    elif db_url.startswith(("postgresql", "postgres")):
        pg_dump = shutil.which("pg_dump")
        if not pg_dump:
            raise RuntimeError("pg_dump CLI was not found on PATH. Install PostgreSQL client tools to back up PostgreSQL.")
        dst_dump = bundle_dir / "database.pgdump"
        cmd = [pg_dump, "--format=custom", "--no-owner", "--no-privileges", f"--file={dst_dump}", _normalize_pg_url(db_url)]
        subprocess.run(cmd, check=True)
        artifacts["database"] = {
            "dialect": "postgresql",
            "file": dst_dump.name,
            "size_bytes": dst_dump.stat().st_size,
            "sha256": sha256_file(dst_dump),
        }
    else:
        raise ValueError(f"Unsupported DATABASE_URL dialect for backup: {db_url.split(':', 1)[0]}")

    storage_zip = bundle_dir / "storage.zip"
    file_count = 0
    with zipfile.ZipFile(storage_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if storage.exists():
            for file_path in sorted(storage.rglob("*")):
                if file_path.is_file():
                    zf.write(file_path, arcname=file_path.relative_to(storage).as_posix())
                    file_count += 1
    artifacts["storage"] = {
        "file": storage_zip.name,
        "files_archived": file_count,
        "size_bytes": storage_zip.stat().st_size,
        "sha256": sha256_file(storage_zip),
    }

    manifest = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "artifacts": artifacts,
    }
    manifest_path = bundle_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return bundle_dir


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a verified backup bundle of CMRL ITAM DB + storage.")
    parser.add_argument("--output-dir", default=str(REPO_ROOT / "backups"), help="Directory to store backup bundle")
    parser.add_argument("--database-url", default=None, help="Override DATABASE_URL")
    parser.add_argument("--storage-dir", default=None, help="Override storage directory")
    args = parser.parse_args()

    bundle = create_backup(
        output_dir=Path(args.output_dir).resolve(),
        database_url=args.database_url,
        storage_dir=Path(args.storage_dir).resolve() if args.storage_dir else None,
    )
    print(f"Backup created successfully: {bundle}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
