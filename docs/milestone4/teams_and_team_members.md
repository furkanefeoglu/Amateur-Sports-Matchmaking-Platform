# Milestone 4 — teams, membership, captaincy, team matches, usability and performance

**Owner:** Abdullah Eren Erentürk (150210327)
**Requirements:** FR-07, FR-08, FR-09, FR-19, FR-20, NFR-03, NFR-05, NFR-07
**Code:** `app/routes/teams.py`, `app/templates/teams/`, `sql/queries/q3_team_statistics.sql`
**Tests:** `python tests/test_teams.py` (65 checks, separate `_test` database)

Routes, Q-03 and the Milestone 3 edge cases are in [../milestone3/teams_and_team_members.md](../milestone3/teams_and_team_members.md).
No table, column or constraint of `teams` and `team_members` changed in this milestone.

## Changes since Milestone 3

| Change | Reason |
|---|---|
| Search teams by name on `/teams/` (`?q=`), combined with the sport and city filters and kept across pages | Listed as remaining work in Milestone 3; finding a team by name is the usual way to apply to it (FR-09) |
| The search uses `ILIKE` with `%`, `_` and `\` escaped | A `%` or `_` typed by the user is a literal character, not a wildcard |
| New route `POST /teams/matches/<id>/withdraw` | The home captain can take back a proposal the opponent has not answered yet (FR-20). Before, a wrong proposal stayed pending until the opponent rejected it or its start time passed |
| "Sent match proposals" table with a Withdraw button on the team page | The captain sees which proposals are still waiting; before, only incoming proposals were listed |
| Match titles, dates and results on the team page link to the match page; opponent names link to their team page | Pages of one workflow are connected (NFR-05), like the links between requests, reviews and matches |
| Proposals whose start time has passed are no longer listed as incoming, sent or upcoming | They can no longer be accepted, so the Accept button only led to an "expired" message |
| Rejecting a proposal asks for confirmation | Rejecting cannot be undone, like leaving, removing a member and withdrawing |

### New route

| Route | Method | View | FR | SQL operation | Status |
|---|---|---|---|---|---|
| `/teams/matches/<match_id>/withdraw` | POST | `teams.withdraw_match` | FR-20 | `SELECT … FOR UPDATE` on the match, UPDATE status = `cancelled` (home captain only, pending only) | Done |

`/teams/` now also accepts `q` (team name). All other routes are unchanged.

### New edge cases

| Case | Handled by | Result |
|---|---|---|
| `%`, `_` or `\` in the name search | `like_pattern()` escapes them before `ILIKE` | Matched literally; the page loads normally |
| Search text longer than a team name | Cut to 80 characters (`VARCHAR(80)`) | Page loads normally |
| The opponent captain, another user or a guest withdraws | Only the home captain may withdraw; `@login_required` | HTTP 403 / redirect to login |
| Withdrawing twice, withdrawing an accepted match, accepting a withdrawn proposal | Match row locked with `FOR UPDATE`, then status check | "This proposal is no longer pending"; the status does not change |
| Unknown proposal ID | `<int:…>` route, row not found | HTTP 404 |
| Proposal whose start time has passed | `start_time > LOCALTIMESTAMP` in the lists; time check in `accept_match` | Not listed; accepting it with a direct request shows "This proposal has expired" |

A withdrawn proposal is not deleted. It stays as a `cancelled` match, like a rejected one, so the history of the two
teams is complete.

## NFR-05 — usability

- **Two clicks:** "Teams" and "Team statistics (Q-03)" are in the menu. From a team page every match and every
  opponent team is one more click away.
- **Captain actions on one page:** edit, propose a match, answer incoming proposals, withdraw sent proposals, change
  positions, remove members, transfer captaincy and delete the team are all on the team page. Leaving, removing a
  member, rejecting and withdrawing a proposal ask for confirmation; deleting a team opens a confirmation page.
- **Clear errors:** form errors are shown as messages above the form, and the entered values are kept on the
  proposal form.

## NFR-07 — performance

| Page / filter | Index |
|---|---|
| Team list filtered by sport and city | `idx_teams_sport_city` |
| "My teams" and "is this user a member?" (`user_id`) | `idx_team_members_user` |
| Members of a team, duplicate membership | primary key `(team_id, user_id)` |
| Teams of a captain | `idx_teams_captain` |
| Matches of a team (team page, Q-03, cancelling matches when a team is deleted) | `idx_matches_home_team`, `idx_matches_away_team` (partial) |
| Same team name in the same sport | `uq_teams_sport_name` on `(sport_id, LOWER(TRIM(name)))` |

The team list and Q-03 show 20 rows per page, and page numbers out of range are clamped to the last page.
Measured with Flask's test client on PostgreSQL 16.16 and the sample data (30 teams, 208 memberships, 496 matches):
37 page views (list, search, filters, Q-03 and every team page) all returned 200; the slowest needed 39 ms
(Q-03 and a team page), the median was 28 ms.

## Known limits

- The name search has no index; `ILIKE '%…%'` reads the whole `teams` table. This is fine for 30 sample teams; a
  trigram index (`pg_trgm`) would be the next step for a much larger table.
- Q-03 counts only `completed` matches with a recorded result; a match whose result was never entered is not counted.
- A proposal whose start time passed without an answer is hidden from the team page but stays `pending` in the
  table; no scheduled job changes its status.
