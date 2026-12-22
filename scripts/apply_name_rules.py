"""Update the unique indexes on team and sport names in an existing database, without changing any data.

    python scripts/apply_name_rules.py

The new indexes also treat Turkish capital letters as the same letter (I/ı and İ/i). A database built with
scripts/setup_db.py already has them. Running the script twice is harmless.
"""
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
url = os.environ.get("DATABASE_URL")
if not url:
    raise SystemExit("Set DATABASE_URL in .env first.")
NAME = "LOWER(TRANSLATE(TRIM(name), 'Iıİ', 'iii'))"  # same expression as in sql/tables/02_sports.sql and 05_teams.sql
RULES = [  # table, id column, indexed columns, index
    ("sports", "sport_id", NAME, "unique_sport_names"),
    ("teams", "team_id", f"sport_id, {NAME}", "uq_teams_sport_name"),
]
with psycopg.connect(url) as conn:  # one transaction: the old indexes stay if anything fails
    same = []
    for table, key, columns, _ in RULES:
        conn.execute(f"LOCK TABLE {table} IN SHARE ROW EXCLUSIVE MODE")
        same += conn.execute(f"""SELECT '{table}: ' || STRING_AGG(name || ' (' || {key} || ')', ', ' ORDER BY {key})
                                 FROM {table} GROUP BY {columns} HAVING COUNT(*) > 1""").fetchall()
    if same:
        raise SystemExit("Nothing changed. Rename these first, their names differ only by letter case:\n"
                         + "\n".join("  " + row[0] for row in same))
    for table, _, columns, index in RULES:
        conn.execute(f"DROP INDEX IF EXISTS {index}")
        conn.execute(f"CREATE UNIQUE INDEX {index} ON {table} ({columns})")
print("The unique indexes on team and sport names are up to date.")
