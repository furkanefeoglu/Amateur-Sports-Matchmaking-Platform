"""Apply the additive review migration to an existing database without dropping data."""
import os
from pathlib import Path
import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / '.env')
url = os.environ.get('DATABASE_URL')
if not url:
    raise SystemExit('Set DATABASE_URL in .env first.')
with psycopg.connect(url) as conn:
    # Serialize simultaneous attempts to apply this migration.
    conn.execute('SELECT pg_advisory_xact_lock(30214003)')
    columns = conn.execute("""SELECT table_name, column_name FROM information_schema.columns
        WHERE table_schema = current_schema() AND ((table_name='venue_booking_prices' AND column_name='booked_hourly_price')
        OR (table_name='messages' AND column_name='original_sender_id'))""").fetchall()
    if len(columns) == 2:
        print('Review migration already applied; no data changed.')
    elif columns:
        raise SystemExit('Partial schema detected. Inspect the database before proceeding.')
    else:
        conn.execute((ROOT / 'sql/tables/14_nurhan_venue_price_and_message_retention.sql').read_text(encoding='utf-8'))
        print('Review migration applied. Existing historical prices are flagged as estimates.')
