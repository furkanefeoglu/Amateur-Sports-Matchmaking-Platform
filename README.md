# Amateur Sports Matchmaking Platform

A web application where amateur athletes find players, teams and matches for football, basketball, volleyball,
tennis, table tennis and padel. Users list their sports and skill levels, organize and join matches at venues,
form teams, rate each other after matches and message each other.

Term project for **BBF 302E – Database Systems (Fall 2026)**, İstanbul Technical University – Group #2.

| Member | Student ID | Tables |
|---|---|---|
| Furkan Efeoğlu (leader) | 150230003 | users, user_sport_profiles, password_reset_tokens, login_attempts |
| Nurhan Aliyev | 150240929 | sports, venues, messages |
| Abdullah Eren Erentürk | 150210327 | teams, team_members |
| Ege Küçük | 150230315 | matches, match_participants, match_results |
| Baturalp Taha Yılmaz | 150220302 | team_requests, player_reviews |

**Stack:** Python, Flask, PostgreSQL 16, psycopg 3 with raw SQL (no ORM).

## Setup

Requirements: Python 3.10+ and PostgreSQL 16 running locally.

1. Clone the repository and open a terminal in its folder.
2. Install the packages: `pip install -r requirements.txt`
3. Copy `.env.example` to `.env` and fill it in:
   - `DATABASE_URL`: your PostgreSQL administrator (postgres) password. Only the setup script and the tests use it.
   - `APP_DATABASE_URL`: choose a password for the `sports_app` role. The web application connects with this
     role, which may only read and change rows (no CREATE, DROP or superuser rights). The setup script creates it.
   - `SECRET_KEY`: a long random value, made with
     `python -c "import secrets; print(secrets.token_hex(32))"`. The app does not start with a short or default key.
4. Create the database, the 16 tables, the sample data and the `sports_app` role: `python scripts/setup_db.py`
5. Start the app: `python run.py` and open http://127.0.0.1:5000

Running step 4 again rebuilds the database from scratch. If you already have a database from before the security
fixes and want to keep it, run `python scripts/apply_security.py` instead. Demo accounts: **admin** (administrator)
and **demo** (regular player); every sample account uses the password `password123`.

Password reset: the app has no e-mail server, so the reset link is not shown anywhere by default. For a local demo
put `SHOW_RESET_LINK=1` in `.env`; the link is then shown on the page and in the terminal. Never use this, or
`FLASK_DEBUG=1`, on a server others can reach. Behind HTTPS set `SESSION_COOKIE_SECURE=1`.
Security fixes and their tests: [docs/milestone4/security_fixes.md](docs/milestone4/security_fixes.md),
`python tests/test_security.py`.

Team members adding pages: see [docs/developer_guide.md](docs/developer_guide.md).
Tests for users and login: `python tests/test_users_auth.py` (uses a separate test database).
Whole-site edge-case tests (all modules together): `python tests/test_edge_cases.py` (uses a separate `_audit` database).
Tests for teams, membership, captaincy and team matches: `python tests/test_teams.py` (uses a separate test database).
Tests for team requests, reviews, moderation, navigation and load times: `python tests/test_requests_reviews.py` (uses a separate test database).

## Repository structure

```
app/                Flask application (routes, templates, database helper app/db.py)
run.py              starts the development server
scripts/setup_db.py creates the database, runs sql/tables in order, inserts sample data, creates the app role
scripts/apply_security.py  updates an older database for the security fixes
sql/tables/         CREATE TABLE scripts, numbered in creation order (foreign-key dependencies)
sql/seed/seed.py    sample data generator (about 11,000 rows, consistent with all constraints)
sql/crud/           CRUD statements of each member, runnable in psql
sql/queries/        complex queries Q-01 … Q-05
tests/              edge-case tests (separate _test database)
docs/               milestone documentation, work plan; docs/milestone4/er_chen.png is the final Chen ER diagram
```
