# Final report — sections for teams, team_members, team matches and Q-03

**Member:** Abdullah Eren Erentürk (150210327), GitHub `erenturkae`
**Tables:** `teams`, `team_members` · **Requirements:** FR-07, FR-08, FR-09, FR-19, FR-20, NFR-03, NFR-05, NFR-07 · **Query:** Q-03

This file follows the numbering of the Milestone 4 Final Report template. Each part is meant to be copied into the
matching section of the shared report. All SQL is the actual code of the final version
(`app/routes/teams.py`, `sql/tables/05_teams.sql`, `sql/tables/06_team_members.sql`,
`sql/queries/q3_team_statistics.sql`). Places marked **[Screenshot …]** need a screenshot of the running application.

---

## 2.4 ER-to-relational mapping and final schema (teams part)

### Mapping

| ER component | Resulting table(s) | Mapping explanation |
|---|---|---|
| Entity **Team** (key `team_id`; attributes name, city, description, created_at) | `teams` | Strong entity → own table. Surrogate key `team_id SERIAL`. `description` is optional (NULL allowed, but not blank). |
| **Sport HAS Team** (1:N; every team has exactly one sport — total participation of Team) | `teams` | 1:N → FK on the N side: `teams.sport_id NOT NULL REFERENCES sports ON DELETE RESTRICT`. A sport with teams cannot be deleted. |
| **User CAPTAINS Team** (1:N; every team has exactly one captain, a user may captain several teams) | `teams` | 1:N → FK on the N side: `teams.captain_id NOT NULL REFERENCES users ON DELETE RESTRICT`. Storing the captain on `teams` (instead of a flag in `team_members`) guarantees exactly one captain per team. |
| **User MEMBER_OF Team** (M:N; relationship attributes position, joined_at) | `team_members` | M:N → junction table with composite PK `(team_id, user_id)`; both FKs `ON DELETE CASCADE`. The relationship attributes become columns. |
| Rule: **the captain is a member** (CAPTAINS ⊆ MEMBER_OF) | `teams`, `team_members` | Composite FK `(team_id, captain_id) → team_members(team_id, user_id)`, `DEFERRABLE INITIALLY DEFERRED`, `ON DELETE RESTRICT`. The captain's membership row cannot be deleted while they are captain. |
| **Team PLAYS_HOME Match** / **Team PLAYS_AWAY Match** (two 1:N relationships, partial on both sides: most matches are not team matches) | `matches` | Two nullable FKs `home_team_id`, `away_team_id → teams ON DELETE SET NULL`, `CHECK (home_team_id <> away_team_id)`. A deleted team's past matches stay in the history. |

Other members' tables also reference `teams`: `team_requests.team_id` (join requests and invitations) and
`messages.team_id` (team board).

### Final schema (DDL)

```sql
CREATE TABLE teams (
    team_id      SERIAL       PRIMARY KEY,
    sport_id     INTEGER      NOT NULL REFERENCES sports(sport_id) ON DELETE RESTRICT,
    captain_id   INTEGER      NOT NULL REFERENCES users(user_id) ON DELETE RESTRICT,
    name         VARCHAR(80)  NOT NULL CHECK (LENGTH(TRIM(name)) > 0),
    city         VARCHAR(50)  NOT NULL CHECK (LENGTH(TRIM(city)) > 0),
    description  TEXT         CHECK (description IS NULL OR LENGTH(TRIM(description)) > 0),
    created_at   TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- A team's name must be unique within the same sport (case-insensitive / trimmed).
CREATE UNIQUE INDEX uq_teams_sport_name ON teams (sport_id, LOWER(TRIM(name)));
CREATE INDEX idx_teams_sport_city ON teams (sport_id, city);
CREATE INDEX idx_teams_captain ON teams (captain_id);

CREATE TABLE team_members (
    team_id    INTEGER     NOT NULL REFERENCES teams(team_id) ON DELETE CASCADE,
    user_id    INTEGER     NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    position   VARCHAR(30) CHECK (position IS NULL OR LENGTH(TRIM(position)) > 0),
    joined_at  TIMESTAMP   NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (team_id, user_id)
);
CREATE INDEX idx_team_members_user ON team_members (user_id);

-- The captain must always be a member of the team.
ALTER TABLE teams
    ADD CONSTRAINT fk_teams_captain_is_member
    FOREIGN KEY (team_id, captain_id) REFERENCES team_members (team_id, user_id)
    ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED;
```

The `ALTER TABLE` is at the end of `06_team_members.sql` because `teams` is created before `team_members`.

**[Screenshot 2.4-a: `\d teams` and `\d team_members` in psql, showing columns, keys, indexes and the deferred FK]**

## 2.5 Changes from previous milestones (teams part)

The tables `teams` and `team_members` did not change after Milestone 2.

| Component | Previous version | Final version | Reason |
|---|---|---|---|
| Accepting a team match (FR-20) | M2: `UPDATE matches SET status = 'open'` | The away captain is added as a participant; status becomes `open` or `full` depending on capacity. The home captain is added when proposing | Both captains are players of the match; a 2-player match must become `full` |
| Leaving / removing a member (FR-08) | M2: only `DELETE FROM team_members` | Also removes the player from the team's upcoming matches (a `full` match becomes `open`) and hands their organized home matches to the captain | A team match may only contain members of the two teams |
| Transferring captaincy (FR-19) | M2: only `UPDATE teams SET captain_id` | Also moves the organizer of upcoming home matches to the new captain | Pending proposals must stay manageable by the current captain |
| Deleting a team (FR-08) | M2: only `DELETE FROM teams` | Upcoming matches of the team are cancelled first, then the team is deleted | With `ON DELETE SET NULL` an upcoming match would have lost a team and stayed open |
| City filter | M2: free text, `LOWER(city) = LOWER(%s)` | City chosen from a fixed list (`app/cities.py`), exact match | Avoids spelling variants of the same city |
| Search by team name | Not planned | `ILIKE` search with escaped wildcards (M4) | Remaining work from Milestone 3 |
| Withdrawing a proposal | Not planned | Home captain can withdraw a pending proposal (M4) | A wrong proposal stayed pending until the opponent answered |
| Expired proposals | Listed until answered | Hidden once the start time has passed (M4) | They can no longer be accepted |
| Sample data | M2 plan: about 240 memberships | 208 memberships (5–10 per team) | Members are drawn from players of the team's city and sport |

---

## 3.1 Functional dependencies and keys

| Relation | Candidate key(s) | Functional dependencies |
|---|---|---|
| teams(team_id, sport_id, captain_id, name, city, description, created_at) | {team_id}; {sport_id, name} | team_id → sport_id, captain_id, name, city, description, created_at; {sport_id, name} → team_id (and therefore all attributes) |
| team_members(team_id, user_id, position, joined_at) | {team_id, user_id} | {team_id, user_id} → position, joined_at |

Prime attributes: `team_id`, `sport_id`, `name` in `teams`; `team_id`, `user_id` in `team_members`.

Business rules behind the dependencies (not taken from sample data):

- `{sport_id, name}` is a candidate key because `uq_teams_sport_name` forbids two teams with the same name in one
  sport. Neither attribute alone is unique: the same name may exist in another sport (the sample data has
  "Şimşekler" in football and in volleyball), and a sport has many teams.
- **No** FD `captain_id → …`: one user may captain several teams.
- **No** FD `captain_id → city`: a team's city is where it plays, not the captain's home city.
- **No** FD `user_id → position`: the same player can be a goalkeeper in one team and a forward in another, so the
  position belongs to the membership.
- Statistics (member count, wins, goals, average rating) are **not stored**; they are computed by Q-03. Stored
  totals would depend on other rows and tables and would need to be updated on every change.

## 3.2 Normal form analysis

| Relation | Normal form | Justification |
|---|---|---|
| teams | BCNF | 1NF: all attributes atomic, no repeating groups (members are in a separate table). The only non-trivial FDs have determinants `team_id` or `{sport_id, name}`, both candidate keys, so every determinant is a superkey (BCNF, which implies 2NF and 3NF). |
| team_members | BCNF | 1NF: atomic attributes. The only non-trivial FD is `{team_id, user_id} → position, joined_at`; its determinant is the key. There is no partial dependency (position and joined_at depend on the membership, not on the team or the user alone) and no transitive dependency. |

## 3.3 Normalization process

No decomposition was needed for the final tables, because the design started from the entities and the M:N
relationship (Section 2.4). To show why this split is necessary, consider a single roster table that a spreadsheet
would use:

`Roster(team_id, team_name, sport_id, sport_name, captain_id, captain_username, user_id, username, position, joined_at)`
with key `{team_id, user_id}` and the FDs

- team_id → team_name, sport_id, captain_id (partial dependency on the key → violates 2NF)
- user_id → username (partial dependency → violates 2NF)
- sport_id → sport_name and captain_id → captain_username (transitive dependencies → violate 3NF)

Anomalies: renaming a team updates one row per member; a team without members cannot be stored; removing the last
member loses the team.

Decomposition:

1. `teams(team_id, team_name, sport_id, captain_id)` — removes `team_id →` partial dependency
2. `team_members(team_id, user_id, position, joined_at)` — what depends on the whole key
3. `users(user_id, username, …)` and `sports(sport_id, sport_name, …)` — remove the transitive dependencies
   (these tables belong to other members)

Each step is **lossless**: the common attribute of every split (`team_id`, `user_id`, `sport_id`, `captain_id = user_id`)
is a key of one of the two resulting relations. It is **dependency preserving**: every FD above lies inside one of
the final relations.

---

## 4.1 CRUD operations (teams part)

Responsible member for all rows: **Abdullah Eren Erentürk**.

| Operation / FR ID | C/R/U/D | Role / route | Tables |
|---|---|---|---|
| Create team / FR-07 | C | User / `POST /teams/new` | teams, team_members |
| Browse and search teams / FR-09 | R | Guest, user / `GET /teams/` | teams, sports, users, team_members |
| Team page (members, statistics, results, proposals) / FR-09 | R | Guest, user / `GET /teams/<id>` | teams, team_members, users, matches, match_results, venues, player_reviews |
| Team statistics Q-03 / FR-09 | R | Guest, user / `GET /teams/statistics` | teams, sports, users, team_members, matches, match_results, player_reviews |
| Edit team / FR-08 | U | Captain / `POST /teams/<id>/edit` | teams |
| Change a member's position / FR-08 | U | Captain / `POST /teams/<id>/members/<user_id>/position` | team_members |
| Transfer captaincy / FR-19 | U | Captain / `POST /teams/<id>/transfer` | teams, matches |
| Leave team / FR-08 | D | Member / `POST /teams/<id>/leave` | team_members, match_participants, matches (teams if last member) |
| Remove member / FR-08 | D | Captain / `POST /teams/<id>/members/<user_id>/remove` | team_members, match_participants, matches |
| Delete team / FR-08 | D | Captain / `GET, POST /teams/<id>/delete` | teams (cascades to team_members, team_requests, team messages), matches |
| Propose team match / FR-20 | C | Captain / `POST /teams/<id>/propose` | matches, match_participants |
| Accept proposal / FR-20 | U (+C) | Opponent captain / `POST /teams/matches/<id>/accept` | matches, match_participants |
| Reject proposal / FR-20 | U | Opponent captain / `POST /teams/matches/<id>/reject` | matches |
| Withdraw proposal / FR-20 | U | Proposing captain / `POST /teams/matches/<id>/withdraw` | matches |

## 4.2 CRUD implementation and evidence

All statements are parameterized (`%s` / `%(name)s`); no user input is formatted into SQL. Database errors are caught
as `psycopg` exceptions, the transaction is rolled back and a message is shown; the user never sees a server error.

### Create team (FR-07)

```sql
-- one transaction; the deferred FK fk_teams_captain_is_member is checked at COMMIT
INSERT INTO teams (sport_id, captain_id, name, city, description)
VALUES (%s, %s, %s, %s, %s) RETURNING team_id;
INSERT INTO team_members (team_id, user_id, position) VALUES (%s, %s, %s);
```

- Input: sport, name, city (from the list), optional description and own position. The creator becomes captain.
- Validation: sport must exist, name not blank, city from `app/cities.py`. A duplicate name in the same sport
  (any case) raises `UniqueViolation` → "A team named … already exists in Football."
- Consistency: both inserts are in `with conn.transaction()`; if one fails, neither row is stored.

**[Screenshot 4.2-a: team list before; create form; team page after creation showing the creator as captain]**
**[Screenshot 4.2-b: error message for a duplicate name with different case]**

### Read: browse, search and team page (FR-09)

```sql
SELECT t.team_id, t.name, t.city, s.name AS sport, u.username AS captain,
       COUNT(tm.user_id) AS member_count
FROM teams t
JOIN sports s ON s.sport_id = t.sport_id
JOIN users u ON u.user_id = t.captain_id
LEFT JOIN team_members tm ON tm.team_id = t.team_id
WHERE (%(sport_id)s::integer IS NULL OR t.sport_id = %(sport_id)s)
  AND (%(city)s = '' OR t.city = %(city)s)
  AND (%(q)s = '' OR t.name ILIKE %(pattern)s)
GROUP BY t.team_id, t.name, t.city, s.name, u.username
ORDER BY s.name, t.name
LIMIT %(limit)s OFFSET %(offset)s;
```

- `pattern` is built by `like_pattern()`, which escapes `\`, `%` and `_`, so a typed `%` is not a wildcard.
- 20 rows per page; a page number beyond the last page shows the last page.
- The team page reads the members, the statistics of the team (same calculation as Q-03 for one team), the last
  five results, upcoming matches and, for the captain, incoming and sent proposals.

**[Screenshot 4.2-c: team list filtered by sport and searched by name]**
**[Screenshot 4.2-d: team page with members, statistics and last five results]**

### Update: edit team, position, transfer captaincy (FR-08, FR-19)

```sql
UPDATE teams SET name = %s, city = %s, description = %s
WHERE team_id = %s AND captain_id = %s;

UPDATE team_members SET position = %s WHERE team_id = %s AND user_id = %s;

-- transfer, one transaction, only after checking that the new captain is a member
UPDATE teams SET captain_id = %s WHERE team_id = %s AND captain_id = %s;
UPDATE matches SET organizer_id = %s
WHERE home_team_id = %s AND organizer_id = %s
  AND status IN ('pending', 'open', 'full') AND start_time > CURRENT_TIMESTAMP;
```

- Only the captain may use these routes (`require_captain` → HTTP 403 for others). `AND captain_id = %s` in the
  UPDATE repeats the check in SQL.
- Transfer to a non-member → "Captaincy can only be transferred to a current member of the team." If the check were
  bypassed, the composite FK would still reject the update.

**[Screenshot 4.2-e: team page before and after transferring captaincy (captain badge moves)]**
**[Screenshot 4.2-f: another user opening the edit page → 403 page]**

### Delete: leave, remove member, delete team (FR-08)

```sql
-- leave (one transaction)
SELECT team_id FROM teams WHERE team_id = %s FOR UPDATE;      -- serialize concurrent leaves
DELETE FROM team_members WHERE team_id = %s AND user_id = %s;
-- release the player from the team's upcoming matches
DELETE FROM match_participants mp USING matches m
WHERE mp.match_id = m.match_id AND mp.user_id = %s
  AND (m.home_team_id = %s OR m.away_team_id = %s)
  AND m.status IN ('pending', 'open', 'full') AND m.start_time > CURRENT_TIMESTAMP
RETURNING m.match_id;
UPDATE matches SET status = 'open' WHERE match_id = ANY(%s) AND status = 'full';

-- last member leaves, or the captain deletes the team
UPDATE matches SET status = 'cancelled'
WHERE (home_team_id = %s OR away_team_id = %s)
  AND status IN ('pending', 'open', 'full') AND end_time > CURRENT_TIMESTAMP;
DELETE FROM teams WHERE team_id = %s AND captain_id = %s;
```

- The captain cannot leave while other members remain ("Transfer captaincy to another member before you leave") and
  cannot remove themselves. The deferred FK with `ON DELETE RESTRICT` enforces the same rule in the database.
- The last member leaving deletes the team and cancels its upcoming matches.
- Deleting a team cascades to `team_members`, `team_requests` and the team board messages; past matches keep their
  result with the team set to NULL.

**[Screenshot 4.2-g: captain trying to leave → message; member leaving → member count decreases]**
**[Screenshot 4.2-h: delete confirmation page; team list after deletion]**

### Team matches: propose, accept, reject, withdraw (FR-20)

```sql
-- propose (captain of the home team), one transaction
INSERT INTO matches (venue_id, organizer_id, home_team_id, away_team_id, title,
                     start_time, end_time, capacity, min_skill, max_skill, status)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending') RETURNING match_id;
INSERT INTO match_participants (match_id, user_id, side, status) VALUES (%s, %s, 'home', 'joined');

-- accept (captain of the away team), one transaction
SELECT … FROM matches m … WHERE m.match_id = %s FOR UPDATE OF m;
INSERT INTO match_participants (match_id, user_id, side, status)
VALUES (%s, %s, 'away', 'joined') ON CONFLICT (match_id, user_id) DO NOTHING;
UPDATE matches m
SET status = CASE WHEN (SELECT COUNT(*) FROM match_participants mp
                        WHERE mp.match_id = m.match_id) >= m.capacity
                  THEN 'full' ELSE 'open' END
WHERE m.match_id = %s AND m.away_team_id = %s AND m.status = 'pending';

-- reject (away captain) / withdraw (home captain)
UPDATE matches SET status = 'cancelled'
WHERE match_id = %s AND away_team_id = %s AND status = 'pending';   -- reject
UPDATE matches SET status = 'cancelled'
WHERE match_id = %s AND home_team_id = %s AND status = 'pending';   -- withdraw
```

- Validation when proposing: opponent of the same sport and not the own team, venue of the same sport, end after
  start, start in the future, capacity ≥ 2, 1 ≤ min skill ≤ max skill ≤ 5. A venue that is already booked at an
  overlapping time is rejected by the `EXCLUDE` constraint on `matches` and shown as a message.
- Only the away captain may accept or reject, only the home captain may withdraw (HTTP 403 otherwise).
- The match row is locked (`FOR UPDATE`), so two answers at the same time cannot both succeed; the second one gets
  "This proposal is no longer pending". A proposal whose start time has passed cannot be accepted.

**[Screenshot 4.2-i: propose form; home team page with the sent proposal]**
**[Screenshot 4.2-j: away team page with the incoming proposal; after accepting, the match is open]**

Tests: `python tests/test_teams.py` runs 65 checks for these operations on a separate `_test` database.

## 4.3 Complex SQL queries (teams part)

| Query ID / purpose | Related FR ID | Tables / SQL techniques | Responsible member |
|---|---|---|---|
| Q-03 Team statistics: member count, matches played, wins, draws, losses, goals scored and conceded, average member rating per team | FR-09 | teams, sports, users, team_members, matches, match_results, player_reviews / two CTEs, joins, `LEFT JOIN`, `GROUP BY`, conditional aggregation `SUM(CASE …)`, correlated scalar subquery with nested `IN` subquery, `COALESCE`, `ROUND` | Abdullah Eren Erentürk |

Changes since M2: none in the SQL. In Flask the query file is used as a subquery so the page can add sport and city
filters and pagination (Section 4.4).

## 4.4 Complex query implementation and evidence — Q-03

**Source:** `sql/queries/q3_team_statistics.sql` · **Route:** `GET /teams/statistics` (`teams.statistics`)

```sql
WITH member_counts AS (
    SELECT team_id, COUNT(*) AS member_count
    FROM team_members
    GROUP BY team_id
),
match_stats AS (
    SELECT t.team_id,
           COUNT(*) AS matches_played,
           COALESCE(SUM(CASE
               WHEN (m.home_team_id = t.team_id AND mr.home_score > mr.away_score)
                 OR (m.away_team_id = t.team_id AND mr.away_score > mr.home_score)
               THEN 1 ELSE 0 END), 0) AS wins,
           COALESCE(SUM(CASE WHEN mr.home_score = mr.away_score THEN 1 ELSE 0 END), 0) AS draws,
           COALESCE(SUM(CASE
               WHEN (m.home_team_id = t.team_id AND mr.home_score < mr.away_score)
                 OR (m.away_team_id = t.team_id AND mr.away_score < mr.home_score)
               THEN 1 ELSE 0 END), 0) AS losses,
           COALESCE(SUM(CASE
               WHEN m.home_team_id = t.team_id THEN mr.home_score
               WHEN m.away_team_id = t.team_id THEN mr.away_score
               ELSE 0 END), 0) AS goals_scored,
           COALESCE(SUM(CASE
               WHEN m.home_team_id = t.team_id THEN mr.away_score
               WHEN m.away_team_id = t.team_id THEN mr.home_score
               ELSE 0 END), 0) AS goals_conceded
    FROM teams t
    JOIN matches m ON m.status = 'completed'
                  AND t.team_id IN (m.home_team_id, m.away_team_id)
    JOIN match_results mr ON mr.match_id = m.match_id
    GROUP BY t.team_id
)
SELECT t.team_id, t.name AS team_name, t.city, s.name AS sport_name,
       u_cap.username AS captain_username,
       COALESCE(mc.member_count, 0) AS member_count,
       COALESCE(ms.matches_played, 0) AS matches_played,
       COALESCE(ms.wins, 0) AS wins,
       COALESCE(ms.draws, 0) AS draws,
       COALESCE(ms.losses, 0) AS losses,
       COALESCE(ms.goals_scored, 0) AS goals_scored,
       COALESCE(ms.goals_conceded, 0) AS goals_conceded,
       ROUND((
           SELECT AVG(r.rating)
           FROM player_reviews r
           WHERE NOT r.is_hidden
             AND r.reviewed_id IN (SELECT tm_sub.user_id FROM team_members tm_sub
                                   WHERE tm_sub.team_id = t.team_id)
       ), 2) AS avg_member_rating
FROM teams t
JOIN sports s ON s.sport_id = t.sport_id
JOIN users u_cap ON u_cap.user_id = t.captain_id
LEFT JOIN member_counts mc ON mc.team_id = t.team_id
LEFT JOIN match_stats ms ON ms.team_id = t.team_id
ORDER BY wins DESC, goals_scored DESC, t.name;
```

**Logic**

- Member counts and match statistics are aggregated in **separate CTEs** and joined afterwards. Joining
  `team_members` and `matches` in one `GROUP BY` would multiply the rows (members × matches) and inflate every count.
- A team can be the home or the away side, so each `CASE` checks which side the team was on before comparing scores.
- Only `completed` matches with a row in `match_results` are counted.
- `LEFT JOIN` + `COALESCE` keep teams without matches in the result with zeros.
- The average rating uses only reviews that are **not hidden** by an admin (FR-21) and includes all current members.

**Input:** none in the SQL. The page adds optional filters (sport, city) and pagination by wrapping the file:
`SELECT * FROM (<Q-03>) s WHERE … ORDER BY s.wins DESC, s.goals_scored DESC, s.team_name LIMIT 20 OFFSET …`.

**Output:** one row per team, 30 rows on the sample data. First rows (PostgreSQL 16, sample data):

| team | city | sport | captain | members | played | W | D | L | scored | conceded | avg rating |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Gece Kuşları | İstanbul | Basketball | arda.ucar | 5 | 4 | 4 | 0 | 0 | 309 | 226 | 3.83 |
| Rüzgar | İstanbul | Football | selim.yildirim51 | 6 | 6 | 4 | 0 | 2 | 26 | 13 | 3.70 |
| Aslanlar | İstanbul | Football | pinar.aslan | 7 | 4 | 3 | 0 | 1 | 20 | 18 | 3.91 |
| Şimşekler | İstanbul | Football | umut.kara | 7 | 4 | 3 | 0 | 1 | 20 | 15 | 3.94 |
| Boğaziçi | İstanbul | Football | umut.celik | 7 | 4 | 3 | 0 | 1 | 18 | 11 | 3.59 |
| … | | | | | | | | | | | |
| Şimşekler | İstanbul | Volleyball | ahmet.kilic | 5 | 0 | 0 | 0 | 0 | 0 | 0 | 3.67 |

The last row shows a team without completed matches (zeros instead of a missing row) and the same team name in a
different sport. Basketball scores are points, so "scored" is much higher than in football.

**[Screenshot 4.4-a: Q-03 query and its output in psql]**
**[Screenshot 4.4-b: `/teams/statistics` page, unfiltered and filtered by sport]**

---

## 5.3 Routes, pages and database operations (teams part)

| Route / method | View function / page | FR ID / role | DB operation / query ID |
|---|---|---|---|
| `/teams/` (GET) | `list_teams` / `teams/list.html` | FR-09 / guest, user | SELECT with sport, city and name filters, paginated |
| `/teams/statistics` (GET) | `statistics` / `teams/statistics.html` | FR-09 / guest, user | Q-03, paginated |
| `/teams/<id>` (GET) | `detail` / `teams/detail.html` | FR-09, FR-20 / guest, user | SELECT team, members, statistics, results, matches, proposals |
| `/teams/new` (GET, POST) | `create` / `teams/form.html` | FR-07 / user | INSERT teams + team_members |
| `/teams/<id>/edit` (GET, POST) | `edit` / `teams/form.html` | FR-08 / captain | UPDATE teams |
| `/teams/<id>/members/<user_id>/position` (POST) | `update_position` | FR-08 / captain | UPDATE team_members |
| `/teams/<id>/transfer` (POST) | `transfer` | FR-19 / captain | UPDATE teams, matches |
| `/teams/<id>/leave` (POST) | `leave` | FR-08 / member | DELETE team_members (+ teams if last member) |
| `/teams/<id>/members/<user_id>/remove` (POST) | `remove_member` | FR-08 / captain | DELETE team_members |
| `/teams/<id>/delete` (GET, POST) | `delete` / `teams/delete.html` | FR-08 / captain | UPDATE matches, DELETE teams |
| `/teams/<id>/propose` (GET, POST) | `propose` / `teams/propose.html` | FR-20 / captain | INSERT matches + match_participants |
| `/teams/matches/<id>/accept` (POST) | `accept_match` | FR-20 / opponent captain | INSERT match_participants, UPDATE matches |
| `/teams/matches/<id>/reject` (POST) | `reject_match` | FR-20 / opponent captain | UPDATE matches |
| `/teams/matches/<id>/withdraw` (POST) | `withdraw_match` | FR-20 / proposing captain | UPDATE matches |

Access rules: routes that change data use `@login_required` (guests are sent to the login page) and an ownership
check (`require_captain`, or the captain of the right side for proposals) that returns HTTP 403. Unknown IDs return 404.

## 5.5 Authentication and authorization (teams part)

Login and sessions are Furkan's part; the team routes use the shared helpers `g.user` and `@login_required`
(`app/auth.py`). Roles inside a team are derived from the data, not stored as a role:

| Role | How it is determined | Allowed |
|---|---|---|
| Guest | `g.user` is None | Browse teams, team pages, Q-03 |
| User | logged in, not a member | Create a team, apply to join (Baturalp's route) |
| Member | row in `team_members` | Leave the team |
| Captain | `teams.captain_id = g.user.user_id` | Edit, positions, remove members, transfer, delete, propose, withdraw |
| Opponent captain | captain of `matches.away_team_id` | Accept or reject a proposal |

**[Screenshot 5.5-a: a member (not captain) posting to the edit or remove route → 403 page]**
**[Screenshot 5.5-b: a guest opening `/teams/new` → login page]**

---

## 6.2 Final data population (teams part)

| Table | Source / method | Actual rows | Script / consistency notes |
|---|---|---|---|
| teams | Generated by `sql/seed/seed.py` (Faker, Turkish locale, fixed seed 302): 17 football, 8 basketball, 5 volleyball teams in İstanbul, Ankara, İzmir and Bursa | 30 | Names unique per sport; captain is the first member; inserted together with the members in one transaction, so the deferred captain FK is checked at COMMIT |
| team_members | Same script: 5–10 members per team (average 6.9), drawn from active players of the team's city who have a profile for the sport; position taken from the sport's position list | 208 | No duplicate pairs (PK); 0 teams whose captain is not a member; 49 players are in more than one team |
| matches (team matches) | Same script: pairs of teams of the same sport and city | 66 of 496 | 46 completed (with results), 9 pending, 6 open, 5 full; gives Q-03 meaningful results |

## 6.3 Challenges and solutions (teams part)

| Challenge | Solution / design decision | Result / remaining limitation |
|---|---|---|
| "The captain must be a member" is a circular reference: `teams` needs the membership, the membership needs the team | Composite FK `(team_id, captain_id) → team_members`, `DEFERRABLE INITIALLY DEFERRED`; team and captain membership inserted in one transaction | Rule enforced by the database; the captain's membership cannot be deleted while they are captain |
| Same team name with different case or spaces | Unique expression index on `(sport_id, LOWER(TRIM(name)))` | "Kartal SK" and "kartal sk " are the same name in one sport, allowed in different sports |
| Two members leaving at the same time could leave a team with zero members but not deleted | `SELECT … FOR UPDATE` on the team row before counting members | The last leave always deletes the team |
| Deleting a team or a member left matches with missing teams or non-members | Cancel upcoming team matches before deleting a team; remove a leaving member from upcoming team matches; `ON DELETE SET NULL` keeps past matches | Match history stays; no open match refers to a deleted team |
| Accepting / rejecting / withdrawing the same proposal at once | Match row locked with `FOR UPDATE`, status checked inside the transaction, `WHERE … status = 'pending'` in the UPDATE | Only the first answer is applied |
| Q-03 counts were inflated when members and matches were joined in one query | Separate CTEs for member counts and match statistics | Correct counts; teams without matches shown with zeros |
| `%` and `_` in the name search acted as wildcards | Escape them before `ILIKE` | Literal search; the search does not use an index (fine for 30 teams) |

---

## 7. Individual contribution (row for the table)

| Member / student ID | GitHub username | Tables / FR IDs | Implemented work / query IDs |
|---|---|---|---|
| Abdullah Eren Erentürk / 150210327 | `erenturkae` | teams, team_members / FR-07, FR-08, FR-09, FR-19, FR-20 | Schema, constraints and CRUD SQL of both tables; Flask blueprint `app/routes/teams.py` and templates `app/templates/teams/` (create, browse and search, team page, edit, positions, leave, remove, transfer captaincy, delete, propose / accept / reject / withdraw team matches); Q-03 team statistics query and page; `tests/test_teams.py` (65 checks); docs in `docs/milestone2-4/teams_and_team_members.md` |
