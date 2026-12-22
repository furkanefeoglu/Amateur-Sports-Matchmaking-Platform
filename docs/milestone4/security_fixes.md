# Security fixes after the database security test

The security test report listed 3 high (Y), 4 medium (O) and 7 low (D) findings. All of them are fixed.
Every finding has at least one check in `tests/test_security.py` (63 checks), which repeats the attack from
the report and expects it to fail. The other six test scripts were updated and still pass.

| # | Finding | Fix | Files |
|---|---|---|---|
| Y-1 | `run.py` always ran with `debug=True`, and in debug mode the reset link was shown on the page, so anyone could reset the admin password | Debug mode only with `FLASK_DEBUG=1`, server listens on 127.0.0.1. The reset link is shown only with `SHOW_RESET_LINK=1` (local demo); otherwise every request gets the same generic message | `run.py`, `app/__init__.py`, `app/routes/auth.py` |
| Y-2 | `SECRET_KEY=change-me` (and a `dev-only-secret` fallback) let anyone sign a session cookie | No fallback. The app refuses to start when the key is shorter than 16 characters or a known default; `.env.example` shows how to generate one | `app/__init__.py`, `.env.example` |
| Y-3 | The app connected as the `postgres` superuser | `setup_db.py` creates the `sports_app` role (LOGIN, no superuser, no CREATEDB/CREATEROLE) with only SELECT/INSERT/UPDATE/DELETE on the tables and USAGE on the sequences; `CREATE` on schema `public` is revoked from PUBLIC. `run.py` connects with `APP_DATABASE_URL`; `DATABASE_URL` (admin) is only for setup and tests | `scripts/setup_db.py`, `run.py` |
| O-1 | No CSRF token, only SameSite=Lax | Every POST/PUT/PATCH/DELETE whose `Origin` (or else `Referer`) names another host, or `null`, is refused with 403. Together with SameSite=Lax and HttpOnly cookies this blocks cross-site forms. A token per form (Flask-WTF) would need changes to about 60 forms; the Origin check protects all of them in one place | `app/__init__.py` |
| O-2 | Anyone could lock any account for 15 minutes | Failed logins are counted per account **and IP address** in the new `login_attempts` table. An attacker locks only their own address; the owner can still log in from elsewhere | `sql/tables/16_login_attempts.sql`, `app/routes/auth.py` |
| O-3 | Old sessions stayed valid after a password reset | New column `users.session_version`; the reset increases it, and a session whose stored version differs is ended. A suspended user is also logged out at the next request | `sql/tables/01_users.sql`, `app/auth.py`, `app/routes/auth.py` |
| O-4 | The reset link was written to the log at INFO level | The log only says that a link was created for user N, unless `SHOW_RESET_LINK=1` | `app/routes/auth.py` |
| D-1 | User names could be found from the response time and the lock message | Unknown names run a password check against a dummy hash (same time) and are locked the same way (key `name:<name>`) | `app/routes/auth.py` |
| D-2 | No security headers, no Secure cookie flag | Content-Security-Policy, X-Frame-Options: DENY, X-Content-Type-Options: nosniff, Referrer-Policy on every response; `SESSION_COOKIE_SECURE=1` for HTTPS | `app/__init__.py` |
| D-3 | `sport_id=99999999999` gave a 500 error | Values outside the INTEGER range are treated as "not chosen" | `app/routes/users.py` |
| D-4 | Unanswered team proposals could hold a venue forever (39 h) | A match lasts at most 4 hours; a proposal must start at least 24 hours later and can be answered until 24 hours before the start; at most 3 open proposals per team; an expired proposal is cancelled automatically | `app/routes/teams.py`, `app/routes/matches.py` |
| D-5 | Every request ran `UPDATE matches` and `COMMIT` | The hook first runs a cheap `SELECT EXISTS`; the UPDATE runs only when a match has really ended or a proposal has expired | `app/routes/matches.py` |
| D-6 | Guests could see birth dates (KVKK) | Only the owner and admins see the birth date; others see the age | `app/routes/users.py`, `app/templates/users/detail.html` |
| D-7 | Team proposals skipped the skill and time checks for the captains | `propose` and `accept_match` call `eligible()` and `available()` for the captain, as when joining any match | `app/routes/teams.py` |

## Notes

- The Content-Security-Policy allows inline scripts (`'unsafe-inline'`) because some templates use small
  `onclick` / `onsubmit` handlers. All user text is escaped by Jinja, so this is not an XSS hole today.
- `scripts/apply_security.py` updates a database created before these fixes (adds `session_version` and
  `login_attempts`, removes the old `failed_login_count` / `locked_until` columns, creates the app role).
- After pulling, every member must update `.env`: a new `SECRET_KEY` and the `APP_DATABASE_URL` line, then run
  `python scripts/setup_db.py` again.
