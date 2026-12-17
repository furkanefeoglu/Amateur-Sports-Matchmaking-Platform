# Milestone 3 — team requests, player reviews, moderation and Q-05

**Owner:** Baturalp Taha Yılmaz (150220302)
**Requirements:** FR-13, FR-14, FR-15, FR-21, NFR-03, NFR-07, NFR-09
**Code:** `app/routes/team_requests.py`, `app/routes/reviews.py`, `app/templates/team_requests/`, `app/templates/reviews/`
**Tests:** `python tests/test_requests_reviews.py` (132 checks, separate `_test` database)

## Routes

| Route | Method | View | FR | SQL operation | Status |
|---|---|---|---|---|---|
| `/requests/` | GET | `team_requests.inbox` | FR-13, FR-14 | SELECT: my invitations and requests, requests of my teams, history (20 per page), teams I can apply to | Done |
| `/requests/apply` | POST | `team_requests.apply` | FR-13 | INSERT join request | Done |
| `/requests/invite` | POST | `team_requests.invite` | FR-13 | INSERT invitation (captain only) | Done |
| `/requests/<id>/accept` | POST | `team_requests.accept` | FR-14 | SELECT … FOR UPDATE, UPDATE status + INSERT team_members in one transaction | Done |
| `/requests/<id>/reject` | POST | `team_requests.reject` | FR-14 | UPDATE status = 'rejected' (receiver only) | Done |
| `/requests/<id>/withdraw` | POST | `team_requests.withdraw` | FR-14 | UPDATE status = 'cancelled' (sender only) | Done |
| `/reviews` | GET | `reviews.index` | FR-15 | SELECT players to rate (recent matches) and my reviews, both paginated | Done |
| `/reviews/new` | POST | `reviews.create` | FR-15 | INSERT … SELECT with the 7-day window | Done |
| `/reviews/<id>/edit` | GET, POST | `reviews.edit` | FR-15 | UPDATE own review | Done |
| `/reviews/<id>/delete` | POST | `reviews.delete` | FR-15 | DELETE own review | Done |
| `/players/<id>/reviews` | GET | `reviews.player_reviews` | FR-15, FR-21 | SELECT visible reviews, average and average per sport | Done |
| `/reports/top-rated` | GET | `reviews.top_rated` | FR-15 | Q-05 (`sql/queries/q5_top_rated_players.sql`) | Done |
| `/admin/reviews` | GET | `reviews.admin_reviews` | FR-21 | SELECT with search and hidden / visible filter | Done |
| `/admin/reviews/<id>/hidden` | POST | `reviews.set_review_hidden` | FR-21 | UPDATE is_hidden | Done |
| `/admin/messages` | GET | `reviews.admin_messages` | FR-21 | SELECT messages with their board or recipient | Done |
| `/admin/messages/<id>/hidden` | POST | `reviews.set_message_hidden` | FR-21 | UPDATE messages.is_hidden | Done |

## Edge cases and how they are handled

| Case | Handled by | Result |
|---|---|---|
| Second pending request for the same team and player (also a join request while an invitation is waiting) | Partial unique index `uq_team_requests_one_pending` | Message that names the waiting request |
| Applying to a team you are in, inviting a member or yourself | Flask check on `team_members` | Refused with a message |
| Inviting an unknown or suspended user | Flask check (username compared case-insensitively) | Refused with a message |
| Someone other than the receiver accepts / rejects, someone other than the sender withdraws | Flask: join → captain answers, invite → player answers | HTTP 403 |
| Accepting twice, accepting a rejected or withdrawn request, two clicks at the same time | `SELECT … FOR UPDATE` on the request, then status check | Message; no second membership |
| Accepting the request of a player who became a member another way, or whose account is suspended | Flask check inside the transaction | Refused; the request can still be rejected |
| Rating yourself | Flask check + `CHECK (reviewer_id <> reviewed_id)` | Refused |
| Rating a player who was not in the match, or rating as a non-participant | Composite FKs to `match_participants` | Refused with the reason |
| Rating after 7 days, before the match ends, a cancelled or nonexistent match | `INSERT … SELECT` inserts 0 rows; Flask finds the reason | Refused with the reason |
| Rating the same player twice in a match | `UNIQUE (match_id, reviewer_id, reviewed_id)` | Refused, points to "edit" |
| Rating outside 1–5, non-numeric, decimal; comment > 500 or message > 300 characters | Server-side validation (CHECK / VARCHAR as backup) | Refused with a message |
| Editing someone else's review; editing after the 7-day period | Ownership check / window check | 403 / message |
| Editing or deleting a review hidden by an admin | Flask check | Refused (deleting would allow a new review to replace it) |
| Hidden reviews | `NOT is_hidden` in every read and average (player page, profile, Q-05) | Not shown, not counted |
| Non-admin on moderation pages | `@admin_required` | HTTP 403 |
| Guests on any page that changes data | `@login_required` | Redirect to login |
| Unknown or huge IDs in the URL or the form | `<int:…>` routes, range check before SQL | 404 or message, never a server error |
| Huge or negative page numbers; `%`, `_`, quotes in the search box | Page clamped to the last page; `ILIKE` with escaped wildcards and parameters | Page loads normally |

## Follow-up in Milestone 4

The team page links to "Apply to join" and "Invitations", the profile page shows the latest reviews, and the message
boards leave out hidden messages. Later changes are listed in [../milestone4/requests_and_reviews.md](../milestone4/requests_and_reviews.md).
