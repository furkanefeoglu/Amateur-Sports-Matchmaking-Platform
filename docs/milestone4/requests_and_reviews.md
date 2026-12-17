# Milestone 4 — team requests, player reviews, moderation, usability and performance

**Owner:** Baturalp Taha Yılmaz (150220302)
**Requirements:** FR-13, FR-14, FR-15, FR-21, NFR-05, NFR-07
**Code:** `app/routes/team_requests.py`, `app/routes/reviews.py`, `app/routes/errors.py`
**Tests:** `python tests/test_requests_reviews.py` (149 checks, separate `_test` database)

Routes and the Milestone 3 edge cases are in [../milestone3/requests_and_reviews.md](../milestone3/requests_and_reviews.md).
No table, column or constraint of `team_requests` and `player_reviews` changed in this milestone.

## Changes since Milestone 3

| Change | Reason |
|---|---|
| The admin message list uses `LEFT JOIN users` for the sender and shows "Deleted user #id" | Messages are now kept when an account is deleted (`sender_id` becomes NULL, script 14). With the old inner join an admin could not see or hide those messages (FR-21) |
| Q-05 lists active players only | The player page of a suspended account is closed, so its row in Q-05 was a dead link. The ratings a suspended player received still count in the sport average |
| "Rate the players of this match" button on the match page; team, match and player names are links | Pages of one workflow are connected (NFR-05) |
| Error pages for 400, 403, 404, 405 and 500 inside the site layout | Clear message and the menu stays available (NFR-05). The HTTP status code does not change |
| Menu button and scrolling tables below 760 px | The menu has 14 links or more and some tables have 8 columns, which did not fit on a phone (NFR-05) |
| Applying to or inviting into a team that was deleted a moment ago shows a message | The foreign key rejects the row; the error was not caught before |

## NFR-05 — usability

- **At most two clicks:** the menu is built from the `NAV` list of every blueprint, so each module is one click away.
  The test opens the home page as a guest, a player and an admin, follows the links twice and compares the result with
  all pages in Flask's URL map. The same test reports links that end in an error.
- **Desktop and mobile:** one style sheet, one breakpoint (760 px). Tables scroll inside the page, the page itself does not.
- **Clear errors:** form errors are shown as messages next to the form; HTTP errors use `app/templates/error.html`.

## NFR-07 — performance

| Page / filter | Index |
|---|---|
| My pending requests and invitations (`user_id`, pending) | `idx_team_requests_user_pending` (partial) |
| Pending requests of a team (`team_id`, pending) and "one pending request" rule | `uq_team_requests_one_pending` (partial, unique) |
| Visible reviews and average of a player (`reviewed_id`, not hidden) | `idx_player_reviews_reviewed` (partial) |
| My reviews (`reviewer_id`) | `idx_player_reviews_reviewer` |
| "Have I already rated this player?" (`match_id`, `reviewer_id`, `reviewed_id`) | index of the `UNIQUE` constraint |

Long lists (reviews, request history, admin lists) show 20 rows per page. The test measures every page it opens and
fails if one of them needs 2 seconds or more. On PostgreSQL 16.11 with the sample data the slowest of 779 page views
needed 152 ms. The review queries use their indexes; `team_requests` has only 80 sample rows, so PostgreSQL still
reads the whole table.

## Known limits

- Players can be rated for 7 days after a match. On an older copy of the sample data the list "Players to rate" is
  therefore empty; run `python scripts/setup_db.py` again to create new sample matches.
- Requests are never deleted by users (they are kept as history); they disappear with their team or player.
