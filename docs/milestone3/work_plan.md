# Milestone 3 work plan

**Deadline:** 11 December 2026, 23:59 (progress report on Ninova, submitted by the team leader)

## Status on 4 December 2026 (TA meeting)

| Item | Status |
|---|---|
| 13 tables with PKs, FKs, CHECK, UNIQUE, EXCLUDE and deferred constraints | Done (`sql/tables`) |
| Sample data, consistent with all constraints (~11,000 rows) | Done (`sql/seed/seed.py`) |
| Flask project structure and PostgreSQL connection (psycopg 3, raw SQL) | Done (`app/`) |
| Raw SQL through Flask | Done: home page (row counts, upcoming matches), player list / profile / register / edit, Q-01 page |
| CRUD in raw SQL for each member's tables | `sql/crud/` (one file per member) |
| Complex queries Q-01 … Q-05 | Written and tested on the sample data (`sql/queries`); Q-01 runs in Flask |

## Done by Furkan (5 December)

Log in / log out with sessions, 5-attempt lockout (15 minutes), suspended users blocked, password reset with
hashed one-time tokens (30 minutes), sport profiles (add / update / remove), delete account (cancels upcoming
organized matches; blocked for captains), admin user list with suspend / reactivate. Shared helpers for everyone:
`g.user`, `@login_required`, `@admin_required`, automatic blueprint registration and menu
(see `docs/developer_guide.md`).

## Tasks until 11 December

Each member builds the Flask routes and templates for their own tables and connects their complex query to a page.

| Member | Routes / pages | Requirements | Query page |
|---|---|---|---|
| Furkan Efeoğlu | Login / logout with sessions, 5-attempt lockout, password reset, add / edit / remove sport profiles, delete account, admin: suspend users | FR-01, FR-02, FR-03, FR-16 | Q-01 (done) |
| Nurhan Aliyev | Admin: manage sports and venues; venue search and detail; match and team boards; direct messages | FR-04, FR-05, FR-06, FR-17, FR-18 | Q-02 venue popularity |
| Abdullah Eren Erentürk | Create / browse / edit / delete teams, members, leave team, transfer captaincy, propose and answer team matches | FR-07, FR-08, FR-09, FR-19, FR-20 | Q-03 team statistics |
| Ege Küçük | Organize, edit, cancel a match; search and join / leave (capacity in a transaction); record and correct results; match history | FR-10, FR-11, FR-12 | Q-04 match finder |
| Baturalp Taha Yılmaz | Apply to / invite into a team, accept / reject / withdraw; rate players, edit / delete own review; admin: hide reviews and messages | FR-13, FR-14, FR-15, FR-21 | Q-05 top-rated players |

## Timeline

| Date | Goal |
|---|---|
| 5 Dec | Login and shared helpers (Furkan) merged |
| 5–8 Dec | Each member's routes on their own branch, with a pull request to `main` |
| 9 Dec | All pull requests merged; full test from a clean clone (`setup_db.py`, then every page) |
| 9 Dec | Each member sends their route table, screenshots and remaining work (developer guide, section 6) |
| 11 Dec | Furkan assembles and submits the progress report |

## Rules

- Raw, parameterized SQL only (`%s` placeholders, never string formatting with user input); no ORM.
- Each member commits their own code from their own GitHub account.
- Shared files (`app/__init__.py`, `base.html`) are changed in small pull requests to avoid conflicts.
