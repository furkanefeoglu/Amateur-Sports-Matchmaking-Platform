"""Check the configured database with --check, or install read tracking on M3."""
import argparse
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
STATUS = (ROOT / "sql/queries/message_read_status.sql").read_text(encoding="utf-8")
DDL = ROOT / "sql/tables/15_message_reads.sql"


def _validate(conn):
    # These columns are required to keep archived senders and recipients distinct.
    conn.execute("SELECT original_sender_id, original_recipient_id FROM messages LIMIT 0")
    row = conn.execute(STATUS).fetchone()
    if row["present"] and not row["compatible"]:
        raise RuntimeError("An incompatible message_reads table already exists. No changes saved.")
    return row


def inspect_database(url):
    """Report the connection target and table state using a read-only transaction."""
    with psycopg.connect(url, row_factory=dict_row) as conn:
        conn.read_only = True
        info = conn.info
        print(f"PostgreSQL database {info.dbname} on {info.host or 'local socket'} (port {info.port})")
        row = _validate(conn)
        print("Compatible message_reads table found." if row["present"]
              else "Read tracking is not installed.")
        print("Read-only check complete. No changes made.")


def install(url):
    """Install once, refusing incompatible tables. Never drop or reset any table."""
    with psycopg.connect(url, row_factory=dict_row) as conn:
        conn.execute("SET LOCAL lock_timeout = '5s'")
        conn.execute("SELECT pg_advisory_xact_lock(30215004)")
        _validate(conn)
        conn.execute(DDL.read_text(encoding="utf-8"))
        if not _validate(conn)["compatible"]:
            raise RuntimeError("Receipt table verification failed. No changes saved.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Only inspect the database. No writes.")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    if not os.getenv("DATABASE_URL"):
        raise SystemExit("Set DATABASE_URL in .env first.")
    try:
        if args.check:
            inspect_database(os.environ["DATABASE_URL"])
        else:
            install(os.environ["DATABASE_URL"])
            print("Message read tracking is ready. Existing rows were preserved.")
    except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn) as error:
        raise SystemExit("The database needs the Milestone 3 tables and identity columns.") from error
    except psycopg.errors.ReadOnlySqlTransaction as error:
        raise SystemExit("Read-only connection. No changes saved. Use --check to inspect.") from error
    except psycopg.errors.LockNotAvailable as error:
        raise SystemExit("The database is busy. No changes saved.") from error
    except RuntimeError as error:
        raise SystemExit(str(error)) from error