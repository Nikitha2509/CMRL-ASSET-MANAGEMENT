#!/usr/bin/env python3
"""Verify and safely restore a CMRL ITAM backup bundle (never overwrites live DB without --force)."""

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


def verify_backup(bundle_dir: Path) -> dict:
    manifest_path = bundle_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"manifest.json missing in backup bundle: {bundle_dir}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    artifacts = manifest.get("artifacts", {})
    db_info = artifacts.get("database")
    storage_info = artifacts.get("storage")
    if not db_info or not storage_info:
        raise ValueError("Backup manifest is incomplete")

    db_file = bundle_dir / db_info["file"]
    if not db_file.exists():
        raise FileNotFoundError(f"Database backup artifact missing: {db_file}")
    if sha256_file(db_file) != db_info["sha256"]:
        raise ValueError("Database backup SHA-256 checksum mismatch")

    if db_info["dialect"] == "sqlite":
        with sqlite3.connect(str(db_file)) as conn:
            res = conn.execute("PRAGMA integrity_check;").fetchone()
            if not res or res[0] != "ok":
                raise ValueError(f"SQLite integrity check failed: {res}")

    storage_zip = bundle_dir / storage_info["file"]
    if not storage_zip.exists():
        raise FileNotFoundError(f"Storage archive missing: {storage_zip}")
    if sha256_file(storage_zip) != storage_info["sha256"]:
        raise ValueError("Storage archive SHA-256 checksum mismatch")
    with zipfile.ZipFile(storage_zip, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"Corrupt entry inside storage.zip: {bad}")

    return manifest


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


def restore_backup(
    bundle_dir: Path,
    database_url: str | None = None,
    storage_dir: Path | None = None,
    force: bool = False,
    verify_only: bool = False,
) -> dict:
    manifest = verify_backup(bundle_dir)
    if verify_only:
        return {"verified": True, "restored": False, "manifest": manifest}

    db_info = manifest["artifacts"]["database"]
    storage_info = manifest["artifacts"]["storage"]
    db_url = (database_url or os.getenv("DATABASE_URL") or f"sqlite:///{(BACKEND_DIR / 'cmrl_itam.db').as_posix()}").strip()
    storage = storage_dir or (BACKEND_DIR / "storage")

    if db_info["dialect"] == "sqlite":
        if not db_url.startswith("sqlite"):
            raise ValueError("Backup contains SQLite data, but target DATABASE_URL is not SQLite")
        target_db = _resolve_sqlite_path(db_url)
        if target_db.exists() and not force:
            raise FileExistsError(f"Target database {target_db} already exists. Re-run with --force to overwrite safely.")
        target_db.parent.mkdir(parents=True, exist_ok=True)
        if target_db.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            pre_snapshot = target_db.with_name(f"{target_db.name}.pre_restore_{stamp}")
            with sqlite3.connect(str(target_db)) as cur_conn, sqlite3.connect(str(pre_snapshot)) as snap_conn:
                cur_conn.backup(snap_conn)
        src_db = bundle_dir / db_info["file"]
        with sqlite3.connect(str(src_db)) as src_conn, sqlite3.connect(str(target_db)) as dst_conn:
            src_conn.backup(dst_conn)
    elif db_info["dialect"] == "postgresql":
        if not db_url.startswith(("postgresql", "postgres")):
            raise ValueError("Backup contains PostgreSQL dump, but target DATABASE_URL is not PostgreSQL")
        if not force:
            raise PermissionError("Restoring PostgreSQL overwrites live objects. Pass --force to confirm.")
        pg_restore = shutil.which("pg_restore")
        if not pg_restore:
            raise RuntimeError("pg_restore CLI not found on PATH.")
        dump_file = bundle_dir / db_info["file"]
        subprocess.run(
            [pg_restore, "--clean", "--if-exists", "--no-owner", "--no-privileges", f"--dbname={_normalize_pg_url(db_url)}", str(dump_file)],
            check=True,
        )

    storage.mkdir(parents=True, exist_ok=True)
    storage_zip = bundle_dir / storage_info["file"]
    with zipfile.ZipFile(storage_zip, "r") as zf:
        zf.extractall(storage)

    return {"verified": True, "restored": True, "manifest": manifest}


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify or restore a CMRL ITAM backup bundle.")
    parser.add_argument("bundle_dir", help="Path to cmrl_backup_YYYYMMDD_HHMMSS folder")
    parser.add_argument("--database-url", default=None, help="Target DATABASE_URL")
    parser.add_argument("--storage-dir", default=None, help="Target storage directory")
    parser.add_argument("--verify-only", action="store_true", help="Verify checksums & DB integrity without modifying files")
    parser.add_argument("--force", action="store_true", help="Required to overwrite an existing target database")
    args = parser.parse_args()

    result = restore_backup(
        bundle_dir=Path(args.bundle_dir).resolve(),
        database_url=args.database_url,
        storage_dir=Path(args.storage_dir).resolve() if args.storage_dir else None,
        force=args.force,
        verify_only=args.verify_only,
    )
    print(json.dumps({"verified": result["verified"], "restored": result["restored"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
