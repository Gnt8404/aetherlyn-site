#!/usr/bin/env python3
"""Safe online SQLite backup for the Aetherlyn website.

Uses the SQLite backup API, so it is safe while the site is writing to the
database (WAL mode included). The backup is written to a temporary file,
verified with PRAGMA quick_check and only then moved into place. Old copies
are rotated; nothing from the database is printed.

Configuration (environment or .env in the project root):
  DATABASE_PATH   default: instance/aetherlyn.sqlite3
  BACKUP_DIR      default: <directory of DATABASE_PATH>/backups
  BACKUP_KEEP     default: 20

Usage:
  python scripts/backup_db.py
  python scripts/backup_db.py --source /var/data/aetherlyn.sqlite3 --dest /var/data/backups --keep 30
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def load_env() -> None:
    """Load .env so cron/systemd runs behave like the web process."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(BASE_DIR / ".env")


def resolve_path(raw: str) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = BASE_DIR / path
    return path.resolve()


def parse_keep(raw: str | int) -> int:
    try:
        keep = int(raw)
    except (TypeError, ValueError):
        return 20
    return keep if keep > 0 else 20


def make_backup(source: Path, backup_dir: Path, keep: int, label: str) -> Path | None:
    if not source.exists():
        print(f"[backup] database not found: {source}", file=sys.stderr)
        return None
    if source.stat().st_size == 0:
        print(f"[backup] database is empty, skipping: {source}", file=sys.stderr)
        return None

    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")
    final_path = backup_dir / f"{source.stem}-{stamp}-{label}.sqlite3"
    temp_path = final_path.with_name(final_path.name + ".tmp")

    source_conn = sqlite3.connect(source, timeout=15)
    try:
        dest_conn = sqlite3.connect(temp_path, timeout=15)
        try:
            source_conn.backup(dest_conn)
        finally:
            dest_conn.close()
    finally:
        source_conn.close()

    check_conn = sqlite3.connect(temp_path, timeout=15)
    try:
        row = check_conn.execute("PRAGMA quick_check").fetchone()
    finally:
        check_conn.close()
    if not row or row[0] != "ok":
        temp_path.unlink(missing_ok=True)
        print(f"[backup] integrity check failed for {temp_path.name}", file=sys.stderr)
        return None

    try:
        os.chmod(temp_path, 0o600)
    except OSError:
        pass
    temp_path.replace(final_path)

    copies = sorted(
        backup_dir.glob(f"{source.stem}-*.sqlite3"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    for old in copies[keep:]:
        try:
            old.unlink()
            print(f"[backup] removed old copy: {old.name}")
        except OSError as error:
            print(f"[backup] could not remove {old.name}: {error}", file=sys.stderr)

    size = final_path.stat().st_size
    print(f"[backup] saved {final_path} ({size} bytes, keep={keep})")
    return final_path


def main(argv: list[str] | None = None) -> int:
    load_env()
    parser = argparse.ArgumentParser(description="Create a verified online backup of the Aetherlyn SQLite database.")
    parser.add_argument("--source", default=os.getenv("DATABASE_PATH", "instance/aetherlyn.sqlite3"))
    parser.add_argument("--dest", default=os.getenv("BACKUP_DIR", ""))
    parser.add_argument("--keep", default=os.getenv("BACKUP_KEEP", "20"))
    parser.add_argument("--label", default="auto")
    args = parser.parse_args(argv)

    source = resolve_path(args.source)
    dest = resolve_path(args.dest) if args.dest else source.parent / "backups"
    keep = parse_keep(args.keep)
    label = "".join(ch for ch in args.label if ch.isalnum() or ch in "-_") or "auto"

    backup = make_backup(source, dest, keep, label)
    return 0 if backup else 1


if __name__ == "__main__":
    raise SystemExit(main())
