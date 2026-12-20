# Amateur Sports Matchmaking Platform

A web application where amateur athletes find players, teams and matches for football, basketball, volleyball,
tennis, table tennis and padel. Users list their sports and skill levels, organize and join matches at venues,
form teams, rate each other after matches and message each other.

Term project for **BBF 302E – Database Systems (Fall 2026)**, İstanbul Technical University – Group #2.

| Member | Student ID | Tables |
|---|---|---|
| Furkan Efeoğlu (leader) | 150230003 | users, user_sport_profiles, password_reset_tokens |
| Nurhan Aliyev | 150240929 | sports, venues, messages |
| Abdullah Eren Erentürk | 150210327 | teams, team_members |
| Ege Küçük | 150230315 | matches, match_participants, match_results |
| Baturalp Taha Yılmaz | 150220302 | team_requests, player_reviews |

**Stack:** Python, Flask, PostgreSQL 16, psycopg 3 with raw SQL (no ORM).

## Setup

Requirements: Python 3.10+ and PostgreSQL 16 running locally.

1. Clone the repository and open a terminal in its folder.
2. Install the packages: `pip install -r requirements.txt`
3. Copy `.env.example` to `.env` and write your PostgreSQL password in `DATABASE_URL`.
4. Create the database, the 15 tables and the sample data: `python scripts/setup_db.py`
5. Start the app: `python run.py` and open http://127.0.0.1:5000

Running step 4 again rebuilds the database from scratch. Demo accounts: **admin** (administrator) and **demo**
(regular player); every sample account uses the password `password123`.

Team members adding pages: see [docs/developer_guide.md](docs/developer_guide.md).
Tests for users and login: `python tests/test_users_auth.py` (uses a separate test database).
Whole-site edge-case tests (all modules together): `python tests/test_edge_cases.py` (uses a separate `_audit` database).
Tests for teams, membership, captaincy and team matches: `python tests/test_teams.py` (uses a separate test database).
Tests for team requests, reviews, moderation, navigation and load times: `python tests/test_requests_reviews.py` (uses a separate test database).

## Repository structure

```
app/                Flask application (routes, templates, database helper app/db.py)
run.py              starts the development server
scripts/setup_db.py creates the database, runs sql/tables in order and inserts sample data
sql/tables/         CREATE TABLE scripts, numbered in creation order (foreign-key dependencies)
sql/seed/seed.py    sample data generator (about 11,000 rows, consistent with all constraints)
sql/crud/           CRUD statements of each member, runnable in psql
sql/queries/        complex queries Q-01 … Q-05
tests/              edge-case tests (separate _test database)
docs/               milestone documentation, ER diagram and work plan
```
