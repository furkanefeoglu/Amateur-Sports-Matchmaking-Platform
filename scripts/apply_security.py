"""Upgrade a database created before the security fixes (21 Dec 2026) without losing its data.

    python scripts/apply_security.py

- adds users.session_version (a new password ends older sessions)
- creates login_attempts (failed logins per account and IP address) and drops the old
  users.failed_login_count / users.locked_until columns
- creates or updates the application's role from APP_DATABASE_URL (see scripts/setup_db.py)
A new database built with scripts/setup_db.py already has all of this.
"""
import os
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from setup_db import create_app_role  # noqa: E402


def main():
    load_dotenv(ROOT / ".env")
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set.")
    with psycopg.connect(url) as conn:
        conn.execute("""ALTER TABLE users ADD COLUMN IF NOT EXISTS session_version INTEGER NOT NULL DEFAULT 0
                        CHECK (session_version >= 0)""")
        if not conn.execute("SELECT to_regclass('login_attempts')").fetchone()[0]:
            conn.execute((ROOT / "sql/tables/16_login_attempts.sql").read_text(encoding="utf-8"))
        conn.execute("ALTER TABLE users DROP COLUMN IF EXISTS failed_login_count, DROP COLUMN IF EXISTS locked_until")
    print("Security changes applied (session_version, login_attempts).")
    if os.environ.get("APP_DATABASE_URL"):
        create_app_role(url, os.environ["APP_DATABASE_URL"])


if __name__ == "__main__":
    main()
