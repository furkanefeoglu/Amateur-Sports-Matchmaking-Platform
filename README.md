# PlayMakers

**Amateur Sports Matchmaking Platform:** find players, teams and matches for football, basketball, volleyball,
tennis, table tennis and padel.

[![Tests](https://github.com/furkanefeoglu/amateur-sports-matchmaking-platform/actions/workflows/tests.yml/badge.svg)](https://github.com/furkanefeoglu/amateur-sports-matchmaking-platform/actions/workflows/tests.yml)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask 3](https://img.shields.io/badge/Flask-3-000000?logo=flask&logoColor=white)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Raw SQL, no ORM](https://img.shields.io/badge/SQL-raw%2C%20no%20ORM-0E2342)

![Home page: the court changes between six sports](docs/images/home.gif)

Term project of BBF 302E Database Systems, İstanbul Technical University, Fall 2026 (Group #2).

[Features](#features) · [Screenshots](#screenshots) · [Database](#database) · [Quick start](#quick-start) ·
[Tests](#tests) · [Project structure](#project-structure) · [Team](#team) · [Documentation](docs/README.md)

## Features

- **Matches:** organize a match at a venue, join or leave, record attendance and the score. The last free place can
  never be taken twice, and a venue can never be booked twice for the same time.
- **Match finder:** lists open matches in your city that fit your sports, skill level and free time.
- **Teams:** invitations and join requests, captaincy transfer, match proposals between captains, statistics.
- **Reviews:** players of a match rate each other within 7 days.
- **Messages:** match boards, team boards and direct messages with unread counts.
- **Administration:** sports and venues, suspended users, hidden reviews and messages.
- **Reports:** five complex SQL queries, each behind its own page.

## Screenshots

| | |
|---|---|
| ![Match finder](docs/images/match_finder.png)<br>Match finder (Q-04) | ![Match page](docs/images/match.png)<br>Match page |
| ![Team statistics](docs/images/team_statistics.png)<br>Team statistics (Q-03) | ![Venue popularity](docs/images/venue_popularity.png)<br>Venue popularity and revenue (Q-02) |
| ![Player profile](docs/images/profile.png)<br>Player profile | ![Messages](docs/images/messages.png)<br>Messages with unread counts |

## Database

16 tables, 28 foreign keys and 52 CHECK constraints. Every statement is raw, parameterized SQL sent with psycopg 3.
Rules that must always hold are in the database itself, not only in Flask:

- an `EXCLUDE` constraint blocks overlapping bookings of the same venue;
- composite foreign keys allow a review only between two players of the same match;
- triggers store the price at booking time, so a later price change does not rewrite past revenue;
- the web application connects as `sports_app`, a role that can read and change rows but cannot create or drop tables.

[![Relational schema of the 16 tables](docs/milestone4/relational_diagram_crowfoot.png)](docs/milestone4/relational_diagram_crowfoot.svg)

Conceptual design in Chen notation: [overview](docs/milestone4/er_chen.png) and
[four detail diagrams](docs/README.md#diagrams-of-the-final-database-16-tables).

| Query | Question it answers | SQL techniques |
|---|---|---|
| [Q-01](sql/queries/q1_active_players.sql) | Who played at least 3 matches of a sport in the last 30 days? | 5-table join, `HAVING`, correlated subquery |
| [Q-02](sql/queries/q2_venue_popularity.sql) | Which venues are booked most, and what do they earn [per year](sql/queries/q2_venue_revenue_by_year.sql)? | CTE, `RANK()`, `LAG()`, `generate_series` |
| [Q-03](sql/queries/q3_team_statistics.sql) | Wins, draws, losses and goals of every team | CTEs, conditional aggregation |
| [Q-04](sql/queries/q4_match_finder.sql) | Which open matches fit me? | `NOT EXISTS`, `EXISTS`, `HAVING` |
| [Q-05](sql/queries/q5_top_rated_players.sql) | Who is rated above the average of their sport? | `HAVING` with a correlated subquery |

## Quick start

You need Python 3.10 or newer and PostgreSQL 16 running locally.

**1. Get the code and install the packages**

```
git clone https://github.com/furkanefeoglu/amateur-sports-matchmaking-platform.git
cd amateur-sports-matchmaking-platform
pip install -r requirements.txt
```

**2. Create the settings file:** copy `.env.example` to `.env` and fill it in.

| Setting | Value |
|---|---|
| `DATABASE_URL` | Your PostgreSQL administrator (postgres) password. Only the setup script and the tests use it. |
| `APP_DATABASE_URL` | Choose a password for the `sports_app` role. The setup script creates the role. |
| `SECRET_KEY` | Output of `python -c "import secrets; print(secrets.token_hex(32))"`. The app refuses short or default keys. |

**3. Build the database and start the app**

```
python scripts/setup_db.py
python run.py
```

Open http://127.0.0.1:5000 and log in as `demo` (player) or `admin` (administrator). Every sample account uses the
password `password123`.

> [!NOTE]
> `setup_db.py` rebuilds the database from scratch each time. To keep a database from before the security fixes, run
> `python scripts/apply_security.py` instead. `python scripts/apply_name_rules.py` updates the
> rule for team and sport names (Turkish capital letters) of an existing database without changing its data.

<details>
<summary>Optional settings</summary>

| Setting | Effect |
|---|---|
| `SHOW_RESET_LINK=1` | Shows the password-reset link on the page and in the terminal, because the app has no e-mail server. Local use only. |
| `FLASK_DEBUG=1` | Flask debug mode. Never use it on a server that others can reach. |
| `SESSION_COOKIE_SECURE=1` | Sends the session cookie over HTTPS only. |

</details>

## Tests

Seven scripts, each with its own temporary database, so your data is not touched. GitHub Actions runs all of them on
every push to `main`.

| Script | Covers |
|---|---|
| `python tests/test_users_auth.py` | Registration, login, lockout, password reset, profiles |
| `python tests/test_sports_venues_messages.py` | Sports, venues, messages, unread counts, Q-02 |
| `python tests/test_teams.py` | Teams, membership, captaincy, team matches, Q-03 |
| `python tests/test_matches.py` | Matches, joining at the same time, results, Q-04 |
| `python tests/test_requests_reviews.py` | Requests, reviews, moderation, load times, Q-05 |
| `python tests/test_edge_cases.py` | Rules between modules, on the whole site |
| `python tests/test_security.py` | Repeats the attacks of the [security test](docs/milestone4/security_fixes.md) |

## Project structure

```
app/            Flask application
  routes/       one blueprint per module, registered automatically
  templates/    Jinja2 pages, one folder per module
  static/       styles, scripts, fonts
  db.py         connection per request, query() and execute() helpers
sql/
  tables/       CREATE TABLE scripts, numbered in dependency order
  queries/      complex queries Q-01 to Q-05
  crud/         CRUD statements of each member, runnable in psql
  seed/         sample data generator (about 11,000 rows)
scripts/        database setup and migrations
tests/          seven test scripts
docs/           diagrams, developer guide, milestone notes
run.py          starts the development server
```

## Team

| Member | GitHub | Tables |
|---|---|---|
| Furkan Efeoğlu (team leader) | [@furkanefeoglu](https://github.com/furkanefeoglu) | users, user_sport_profiles, password_reset_tokens, login_attempts |
| Nurhan Aliyev | [@itu-itis24-always01](https://github.com/itu-itis24-always01) | sports, venues, venue_booking_prices, messages, message_reads |
| Abdullah Eren Erentürk | [@erenturkae](https://github.com/erenturkae) | teams, team_members |
| Ege Küçük | [@itu-itis24-kucuke23](https://github.com/itu-itis24-kucuke23) | matches, match_participants, match_results |
| Baturalp Taha Yılmaz | [@BaturalpTaha](https://github.com/BaturalpTaha) | team_requests, player_reviews |

The [Barlow](https://github.com/jpt/barlow) typeface is used under the [SIL Open Font License](app/static/fonts/OFL.txt).
