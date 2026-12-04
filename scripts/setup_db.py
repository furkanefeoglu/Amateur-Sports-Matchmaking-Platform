"""Create the database, all 13 tables and the sample data in one step.

    python scripts/setup_db.py            # create everything (drops existing tables first)
    python scripts/setup_db.py --no-seed  # tables only, no sample data

The connection settings come from DATABASE_URL in the .env file.
"""
import os
import sys
from pathlib import Path

import psycopg
from psycopg import sql
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sql" / "seed"))


def create_database_if_missing(url):
    """Connect to the server's default 'postgres' database and create ours if it does not exist."""
    info = psycopg.conninfo.conninfo_to_dict(url)
    dbname = info.get("dbname")
    info["dbname"] = "postgres"
    with psycopg.connect(psycopg.conninfo.make_conninfo(**info), autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)).fetchone()
        if not exists:
            conn.execute(sql.SQL("CREATE DATABASE {} ENCODING 'UTF8' TEMPLATE template0").format(sql.Identifier(dbname)))
            print(f"Created database {dbname}.")


def create_tables(url):
    files = sorted((ROOT / "sql" / "tables").glob("[0-9][0-9]_*.sql"))
    with psycopg.connect(url) as conn:  # one transaction
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
        for f in files:
            conn.execute(f.read_text(encoding="utf-8"))
            print(f"  {f.name}")
    print(f"Created {len(files)} tables.")


def main():
    load_dotenv(ROOT / ".env")
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set. Copy .env.example to .env and put your PostgreSQL password in it.")
    create_database_if_missing(url)
    create_tables(url)
    if "--no-seed" not in sys.argv:
        import seed
        print("Inserting sample data ...")
        seed.main()


if __name__ == "__main__":
    main()
