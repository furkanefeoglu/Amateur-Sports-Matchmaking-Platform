"""Database access with raw SQL through psycopg 3 (no ORM).

One connection is opened per request and closed when the request ends.
Rows are returned as dictionaries, e.g. row["username"].
"""
from pathlib import Path

import psycopg
from flask import current_app, g
from psycopg.rows import dict_row

QUERY_DIR = Path(__file__).resolve().parent.parent / "sql" / "queries"


def get_db():
    if "db" not in g:
        g.db = psycopg.connect(current_app.config["DATABASE_URL"], row_factory=dict_row)
    return g.db


def close_db(exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        if exc is None:
            conn.commit()
        else:
            conn.rollback()
        conn.close()


def query(sql, params=None, one=False):
    """Run a SELECT and return all rows (or only the first one)."""
    cur = get_db().execute(sql, params)
    return cur.fetchone() if one else cur.fetchall()


def execute(sql, params=None):
    """Run an INSERT / UPDATE / DELETE; returns the cursor (for RETURNING or rowcount)."""
    return get_db().execute(sql, params)


def fold(expression):
    """SQL that makes letter case irrelevant in a search, also for Turkish: I, ı, İ and i become the same
    letter. LOWER and ILIKE alone miss these unless the database has a Turkish locale.
    expression: a column or placeholder written in our own code, never user input.
    The indexes uq_teams_sport_name (05_teams.sql) and unique_sport_names (02_sports.sql) use the same expression."""
    return f"LOWER(TRANSLATE({expression}, 'Iıİ', 'iii'))"


def load_query(filename):
    """Read one of the complex queries from sql/queries, so the SQL lives in one place."""
    return (QUERY_DIR / filename).read_text(encoding="utf-8")


def init_app(app):
    app.teardown_appcontext(close_db)
