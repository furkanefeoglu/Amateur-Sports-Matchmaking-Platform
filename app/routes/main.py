"""Home page: shows that the app is connected to PostgreSQL and how many rows each table has."""
from flask import Blueprint, render_template

from ..db import query

bp = Blueprint("main", __name__)
NAV = [{"label": "Home", "endpoint": "main.index", "show": "all", "order": 0}]

TABLES = ["users", "user_sport_profiles", "password_reset_tokens", "sports", "venues", "messages", "teams",
          "team_members", "matches", "match_participants", "match_results", "team_requests", "player_reviews",
          "venue_booking_prices", "message_reads", "login_attempts"]


@bp.route("/")
def index():
    version = query("SELECT version() AS v", one=True)["v"]
    # one raw SQL statement that counts the rows of all 16 tables
    counts = query(" UNION ALL ".join(
        f"SELECT '{t}' AS table_name, COUNT(*) AS row_count FROM {t}" for t in TABLES))
    # the "players" figure is the number of players in the public list (suspended accounts are not in it)
    players = query("SELECT COUNT(*) AS n FROM users WHERE is_active", one=True)["n"]
    # the "matches" figure is the number of matches in the public list (upcoming and not cancelled)
    matches = query("""SELECT COUNT(*) AS n FROM matches
                       WHERE start_time > NOW() AND status IN ('open', 'full')""", one=True)["n"]
    upcoming = query(
        """SELECT m.match_id, m.title, m.start_time, m.capacity, m.status, v.name AS venue, v.city, s.name AS sport,
                  (SELECT COUNT(*) FROM match_participants p WHERE p.match_id = m.match_id) AS players
           FROM matches m
           JOIN venues v ON v.venue_id = m.venue_id
           JOIN sports s ON s.sport_id = v.sport_id
           WHERE m.start_time > NOW() AND m.status IN ('open', 'full')
           ORDER BY m.start_time, m.match_id
           LIMIT 8""")
    return render_template("index.html", version=version, counts=counts, players=players, matches=matches,
                           upcoming=upcoming)
