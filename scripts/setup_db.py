"""Create the database, all tables, the sample data and the application's database role in one step.

    python scripts/setup_db.py            # create everything (drops existing tables first)
    python scripts/setup_db.py --no-seed  # tables only, no sample data

The connection settings come from the .env file:
- DATABASE_URL      an administrator role (e.g. postgres): creates the database, tables and data.
- APP_DATABASE_URL  the role the web application uses. Its user name and password are taken from
                    this URL; the role is created (or its password updated) and may only read and
                    change rows: no superuser, no CREATE, no DROP, not the owner of any table.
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


def create_app_role(admin_url, app_url):
    """Create the least-privilege role of the web application (security audit Y-3)."""
    admin = psycopg.conninfo.conninfo_to_dict(admin_url)
    app = psycopg.conninfo.conninfo_to_dict(app_url)
    role, password = app.get("user"), app.get("password")
    if not role or not password:
        sys.exit("APP_DATABASE_URL must contain a user name and a password.")
    if role == admin.get("user"):
        sys.exit("APP_DATABASE_URL must use a different role than DATABASE_URL (for example sports_app).")
    if app.get("dbname") != admin.get("dbname"):
        sys.exit("APP_DATABASE_URL and DATABASE_URL must name the same database.")
    name = sql.Identifier(role)
    with psycopg.connect(admin_url) as conn:
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
        verb = "ALTER" if exists else "CREATE"
        conn.execute(sql.SQL(verb + " ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION "
                             "NOBYPASSRLS PASSWORD {}").format(name, sql.Literal(password)))
        conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(admin["dbname"]), name))
        conn.execute(sql.SQL("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(name))
        conn.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}").format(name))
        conn.execute(sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}").format(name))
        # tables added later by the administrator role get the same rights
        conn.execute(sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA public "
                             "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}").format(name))
        conn.execute(sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA public "
                             "GRANT USAGE, SELECT ON SEQUENCES TO {}").format(name))
    print(f"Role {role}: can read and change rows only (no superuser, no CREATE or DROP).")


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
    app_url = os.environ.get("APP_DATABASE_URL")
    if app_url:
        create_app_role(url, app_url)
    else:
        print("APP_DATABASE_URL is not set: the web application will connect with DATABASE_URL.")


if __name__ == "__main__":
    main()
