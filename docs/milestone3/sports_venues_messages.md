# Milestone 3 — sports, venues, messaging and Q-02

**Owner:** Nurhan Aliyev (150240929)  
**Requirements:** FR-04, FR-05, FR-06, FR-17, FR-18, NFR-07, NFR-09; visible-message filtering supports FR-21 (moderation is owned by Baturalp).  
**Code:** `app/routes/sports.py`, `app/routes/venues.py`, `app/routes/messages.py`, `app/templates/sports/`, `app/templates/venues/`, `app/templates/messages/`  
**SQL:** `sql/queries/q2_venue_popularity.sql`, `sql/queries/q2_venue_revenue_by_year.sql`, `sql/tables/14_nurhan_venue_price_and_message_retention.sql`  
**Migration:** `python scripts/apply_review.py`  
**Tests:** `python tests/test_sports_venues_messages.py` (117/117 checks passed locally on 10 December 2026; isolated PostgreSQL database created and removed automatically).

Uses Flask, Jinja and the shared psycopg 3 helpers with parameterized raw SQL. No ORM or SQLite. Blueprints and navigation are registered through the existing application mechanism; no teammate source files were edited.

## Routes

| Route | Method | View | FR | SQL operation | Status |
|---|---|---|---|---|---|
| `/sports/` | GET | `sports.index` | FR-04 | SELECT sports | Done |
| `/sports/new` | GET, POST | `sports.edit` | FR-04 | INSERT sport (admin) | Done |
| `/sports/<id>/edit` | GET, POST | `sports.edit` | FR-04 | SELECT, UPDATE (admin) | Done |
| `/sports/<id>/delete` | POST | `sports.delete` | FR-04 | DELETE (admin) | Done |
| `/venues/` | GET | `venues.index` | FR-05, FR-06 | JOIN, city/sport filters, LIMIT/OFFSET | Done |
| `/venues/<id>` | GET | `venues.detail` | FR-06 | JOIN sport, SELECT upcoming matches | Done |
| `/venues/new` | GET, POST | `venues.edit` | FR-05 | SELECT sports, INSERT RETURNING (admin) | Done |
| `/venues/<id>/edit` | GET, POST | `venues.edit` | FR-05 | SELECT FOR UPDATE, UPDATE (admin) | Done |
| `/venues/<id>/delete` | POST | `venues.delete` | FR-05 | DELETE (admin) | Done |
| `/venues/popularity` | GET | `venues.popularity` | FR-06, Q-02 | CTE, LEFT JOIN, SUM, COUNT, RANK, LAG | Done |
| `/messages/` | GET | `messages.index` | FR-17, FR-18 | JOIN, EXISTS, UNION for available boards and conversations | Done |
| `/messages/direct` | GET | `messages.open_direct` | FR-18 | Redirect to selected conversation | Done |
| `/messages/team/<id>` | GET, POST | `messages.conversation` | FR-17 | SELECT, INSERT … SELECT with membership check | Done |
| `/messages/match/<id>` | GET, POST | `messages.conversation` | FR-17 | SELECT, INSERT … SELECT with participation check | Done |
| `/messages/direct/<id>` | GET, POST | `messages.conversation` | FR-18 | SELECT, INSERT … SELECT with eligibility check | Done |
| `/messages/archived/<id>` | GET; POST rejected (403) | `messages.conversation` | FR-18 | SELECT own archived conversation | Done |

Done denotes implemented routes, not verification of every possible input or of the latest merged team application.

## Edge cases and how they are handled

| Case | Handled by | Result |
|---|---|---|
| Duplicate sport name with different case or surrounding spaces | Unique index on `LOWER(TRIM(name))`; server trims names | Refused with a message |
| Blank sport name, invalid player count or out-of-range value | Server validation; CHECK / SMALLINT as backup | Refused |
| Deleting a sport used by a venue or team | Foreign keys with ON DELETE RESTRICT; rollback | Refused; references preserved |
| Negative, nonnumeric, NaN, infinite, oversized or excessively precise hourly price | Decimal validation; PostgreSQL constraints as backup | Refused with a message |
| Blank venue fields or invalid sport selection | Server validation and foreign key | Refused |
| Deleting a venue referenced by matches | FK RESTRICT; rollback | Refused |
| Changing the sport of a venue with existing matches | Venue row lock and match existence check | Refused |
| City and sport filters together | Parameterized SELECT | Only matching venues shown |
| Changing the current hourly price after booking | Separate `venue_booking_prices` table and trigger | Existing captured booking rates remain unchanged |
| Different booking rates across years | SUM of duration × captured price; annual grouping and LAG | Historical totals and previous-year comparison |
| Cancelled, pending or future bookings | Eligibility filter in Q-02 | Excluded from historical revenue |
| Unused venues or years with no bookings | LEFT JOIN, COALESCE, generated calendar years | Zero totals shown |
| Non-admin changes to sports or venues | `@admin_required` | HTTP 403; guests redirected to login |
| Guest accessing messaging | `@login_required` | Redirect to login |
| Non-member or non-participant accessing a board | Membership/participation query and INSERT … SELECT recheck | HTTP 403; no message inserted |
| Empty, whitespace-only or oversized message | Server trimming and length validation; database constraints | Refused; 2,000 characters accepted |
| Message with no destination or multiple destinations | CHECK on destination columns | Rejected by PostgreSQL |
| Direct message to an unrelated player or oneself | Eligibility and self-message checks | HTTP 403; eligible organizers/captains and existing visible conversations allowed |
| Hidden messages | `NOT is_hidden` in ordinary reads | Stored but not displayed |
| HTML in message body | Jinja escaping | Rendered as text in the tested case |
| Sender or recipient account deleted | ON DELETE SET NULL and preserved original numeric IDs | Message retained; surviving participant can read archived thread |
| Both accounts deleted | Same foreign-key and identity design | Message remains in PostgreSQL |
| Sending to deleted or suspended accounts | Account checks and read-only archive | Refused |
| Leaving a team or match | Membership access checks, independent message storage | Old messages remain; former member loses board access |
| Outsider accessing archived direct conversation | Query restricted to surviving participant and original peer ID | No private content disclosed |
| Venue and conversation page navigation | LIMIT 21, display 20; bounded page input | Paginated lists |

The local suite passed all 117 checks covering these areas. Not every variation in the table is a separate test; the result does not establish correctness for untested cases.

## Changes from Milestone 2

**Historical revenue (Q-02).** Added `venue_booking_prices` with `match_id` as its primary and foreign key, `booked_hourly_price` and `booked_price_is_estimated`. A PostgreSQL trigger captures the rate when a match is inserted and updates the rate for an eligible future match moved to another venue. No columns were added to the existing `matches` table. Q-02 uses duration multiplied by the captured rate; it ranks venues within each sport by ended booking count and also reports booked hours. Cancelled and pending matches, and matches that have not ended, are excluded. Annual totals assign the entire booking to its start year. Current-year totals are year-to-date, not a full-year forecast. The test suite verified two two-hour bookings at 400 and 600, yielding 800 + 1200 = 2000 even after the current price changes. Amounts are estimated booking revenue, not recorded payments. Legacy bookings whose historical prices are unavailable are backfilled using the price at migration and flagged as estimated; missing snapshots also use a flagged fallback.

**Message retention (FR-17/18).** Changed the sender and recipient foreign keys from ON DELETE CASCADE to ON DELETE SET NULL. Added `original_sender_id` and `original_recipient_id` and a trigger to preserve historical identities. The destination CHECK uses the original recipient ID so a direct message remains valid when its recipient is deleted. Board messages use a LEFT JOIN and display “Deleted user” when necessary. Archived conversations are read-only, and hidden messages remain hidden. Users cannot edit or delete messages; administrators retain moderation ownership. Team/match deletion still cascades the corresponding board messages as in Milestone 2. Previously deleted messages cannot be recovered without backups. No deleted username is stored in the added columns; message text may itself contain personal information, so retention policy should be agreed by the team.

## Testing and evidence

Run from the project root with dependencies installed and a local, Git-ignored `.env` containing `DATABASE_URL`, or use `SPORTS_TEST_ADMIN_URL`. The PostgreSQL role must have CREATEDB permission.

```powershell
python tests/test_sports_venues_messages.py
```

The custom PASS/FAIL runner creates a uniquely named database, applies numbered SQL scripts, inserts controlled fixtures, runs real PostgreSQL and Flask test-client checks, and removes its temporary database. It returns a nonzero exit code on failure. The local run reported **117/117 checks passed** and successful cleanup of `sports_messages_test_f3bc2fefc6804137`. Python and Jinja syntax checks also passed. The suite does not establish successful migration of a populated legacy database or compatibility with all later changes to main.

For an existing database, back up the data and use `python scripts/apply_review.py` to apply the migration. Fresh setup applies the numbered SQL scripts automatically. Do not run `setup_db.py` against a database whose data must be preserved: it drops the public schema.

For the official report, capture actual screenshots of the sports/venues administration pages and Q-02 report, a message board or direct conversation, and a database change or test result. Screenshots are not included here.

## Remaining work and integration notes

- Before merge, verify the latest integrated `main`, run the team's other tests, and test the migration against a backed-up copy of an existing database.
- The trigger attached to the shared `matches` table should be reviewed with Ege. His previously reviewed test reproduced the old price-recalculation behavior and may need its expected result updated by him.
- Verify Baturalp's moderation view and Furkan's account-deletion warning with their owners. In the previously reviewed version, an inner join omitted deleted-sender messages from admin moderation, and the account-deletion warning may describe the old CASCADE behavior. No teammate files were changed.
- The developer guide requires every list to be paginated and invalid URL IDs to return 404. Venue lists and conversation messages are paginated, but the sports list, messaging index lists and Q-02 reports are not yet paginated. Venue detail shows at most 20 upcoming matches without page controls. Unknown board IDs currently return 403 like unauthorized boards; very large IDs on sports/venue routes and other untested input boundaries require further checks. These are remaining compliance items, not confirmed test passes.
- Optional contextual links from match/team pages and further UI refinement can be addressed in Milestone 4. Prepare actual screenshots for the official Milestone 3 report.
