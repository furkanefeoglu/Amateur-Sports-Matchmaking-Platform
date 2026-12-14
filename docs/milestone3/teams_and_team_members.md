# Milestone 3 — teams, membership, captaincy, team matches and Q-03

**Owner:** Abdullah Eren Erentürk (150210327)
**Requirements:** FR-07, FR-08, FR-09, FR-19, FR-20, NFR-03, NFR-08, NFR-09
**Code:** `app/routes/teams.py`, `app/templates/teams/`, `sql/queries/q3_team_statistics.sql`
**Tables:** `teams`, `team_members` (`sql/tables/05_teams.sql`, `sql/tables/06_team_members.sql`)
**Tests:** `python tests/test_teams.py` (45 checks, separate `_test` database)

## Routes

| Route | Method | View | FR | SQL operation | Status |
|---|---|---|---|---|---|
| `/teams/` | GET | `teams.list_teams` | FR-09 | SELECT teams with sport, captain and member count, filtered by sport and city (20 per page); SELECT my teams | Done |
| `/teams/statistics` | GET | `teams.statistics` | FR-09 | Q-03 (`sql/queries/q3_team_statistics.sql`) as a subquery, filtered by sport and city, ordered by wins and goals (20 per page) | Done |
| `/teams/<id>` | GET | `teams.detail` | FR-09, FR-20 | SELECT team, members, statistics (CTEs + conditional aggregation), last five results, upcoming matches, incoming proposals | Done |
| `/teams/new` | GET, POST | `teams.create` | FR-07 | INSERT team + INSERT captain into `team_members` in one transaction (deferred FK) | Done |
| `/teams/<id>/edit` | GET, POST | `teams.edit` | FR-08 | UPDATE name, city, description (captain only) | Done |
| `/teams/<id>/members/<user_id>/position` | POST | `teams.update_position` | FR-08 | UPDATE `team_members.position` (captain only) | Done |
| `/teams/<id>/transfer` | POST | `teams.transfer` | FR-19 | UPDATE `teams.captain_id` + UPDATE organizer of upcoming home matches, one transaction | Done |
| `/teams/<id>/leave` | POST | `teams.leave` | FR-08 | `SELECT … FOR UPDATE` on the team, DELETE membership, release the player from upcoming team matches; last member → cancel matches + DELETE team | Done |
| `/teams/<id>/members/<user_id>/remove` | POST | `teams.remove_member` | FR-08 | DELETE membership + release from upcoming team matches (captain only) | Done |
| `/teams/<id>/delete` | GET, POST | `teams.delete` | FR-08 | GET: confirmation page; POST: UPDATE upcoming matches to `cancelled`, DELETE team (captain only) | Done |
| `/teams/<id>/propose` | GET, POST | `teams.propose` | FR-20 | INSERT match with status `pending` + INSERT home captain into `match_participants` | Done |
| `/teams/matches/<match_id>/accept` | POST | `teams.accept_match` | FR-20 | `SELECT … FOR UPDATE`, INSERT away captain, UPDATE status to `open` / `full` (opponent captain only) | Done |
| `/teams/matches/<match_id>/reject` | POST | `teams.reject_match` | FR-20 | UPDATE status = `cancelled` (opponent captain only) | Done |

The team page also links to Baturalp's routes: "Apply" (`team_requests.apply`) for non-members and
"Invitations" (`team_requests.inbox`) for the captain. Players join an accepted team match from Ege's match
page; that route only lets members of the team on the chosen side join.

## Q-03 — team statistics

For every team: member count, matches played, wins, draws, losses, goals scored and conceded (only `completed`
matches with a result), and the average rating of its members from non-hidden reviews.
Techniques: CTEs, joins, conditional aggregation (`SUM(CASE …)`), a correlated subquery for the rating average.
The page wraps the query file as a subquery, so the SQL in `sql/queries/` and the page always match.
The team detail page runs the same calculation for a single team.

## Edge cases and how they are handled

| Case | Handled by | Result |
|---|---|---|
| Blank team name, blank position or description | Flask check + `CHECK (LENGTH(TRIM(…)) > 0)` | Refused with a message |
| City not in the list | Flask check against `app/cities.py` | Refused with a message |
| Same team name in the same sport with different case or spaces | `UNIQUE (sport_id, LOWER(TRIM(name)))` | Refused, names the existing team; same name in another sport is allowed |
| Team without its captain as a member | `FOREIGN KEY (team_id, captain_id) → team_members` (deferred) | Team and captain membership are created in one transaction |
| Joining the same team twice | `PRIMARY KEY (team_id, user_id)` | Refused |
| Someone other than the captain edits, removes members, transfers, proposes or deletes | `require_captain` | HTTP 403 |
| Captain leaves while other members remain | Flask check | Refused: "Transfer captaincy to another member before you leave" |
| Last member leaves | Same transaction, team row locked with `FOR UPDATE` | Upcoming team matches cancelled, team deleted |
| Captain removes themselves | Flask check + `user_id <> captain_id` in the DELETE | Refused |
| Transfer to a non-member or to yourself | Flask check on `team_members` | Refused with a message |
| Captaincy transferred while the old captain organizes upcoming home matches | UPDATE in the same transaction | The new captain becomes the organizer |
| A member leaves or is removed while signed up for the team's upcoming matches | `release_member_from_team_matches` | Player leaves those matches; a `full` match becomes `open` again |
| Team deleted with past or upcoming matches | `ON DELETE SET NULL` on `matches.home_team_id / away_team_id` | Upcoming matches cancelled; past matches stay in the history |
| Proposing a match against your own team | Flask check + `CHECK (home_team_id <> away_team_id)` | Refused |
| Opponent or venue of another sport | Flask check | Refused with a message |
| End before start, start in the past, capacity < 2, skill range outside 1–5 or inverted, non-numeric values | Flask validation (CHECK constraints as backup) | Refused with a message, never a server error |
| Venue already booked at an overlapping time | `EXCLUDE` constraint on `matches` | Shown as "That venue is already booked…" |
| Home captain accepts their own proposal; any other user accepts / rejects | Only the away captain may answer | HTTP 403 |
| Accepting or rejecting twice, or both at the same time | `SELECT … FOR UPDATE` on the match, then status check | "This proposal is no longer pending" |
| Accepting after the start time has passed | Time check inside the transaction | "This proposal has expired" |
| Two-player team match | Status computed from the participant count after accepting | Becomes `full` immediately |
| Guests on any page that changes data | `@login_required` | Redirect to login |
| Unknown or huge IDs in the URL or the form | `<int:…>` routes, range check (`1 … 2147483647`) before SQL | 404 or message |
| Huge or negative page numbers; `%` or `_` in the filters | Page clamped to the last page; exact-match filters passed as parameters | Page loads normally |

## Remaining work for Milestone 4

- Search teams by name (the list filters only by sport and city).
- Show pending proposals sent by my team (outgoing) on the team page, with an option to withdraw them.
