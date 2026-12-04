-- CRUD operations for team_requests and player_reviews
-- Owner: Baturalp Taha Yılmaz
-- Requirements: FR-13, FR-14, FR-15, FR-21
--
-- The statements are the ones in docs/milestone2/team_requests_and_reviews.md (section 5).
-- In the Flask app the values are passed as %s parameters through psycopg. The literal
-- values below let the file be run directly in psql or pgAdmin on the sample data:
--   psql -d sports_matchmaking -f sql/crud/requests_reviews_crud.sql
-- Two demo players are created first, so the file does not depend on generated ids.
-- Everything runs inside one transaction that is rolled back at the end,
-- so running the file does not change the sample data.

BEGIN;

-- Setup: two demo players, both added to the most recent completed match
-- (reviews are only allowed between participants of the same match)
INSERT INTO users (username, email, password_hash, full_name, city)
VALUES ('demo.applicant', 'demo.applicant@example.com', 'scrypt:32768:8:1$example$hash', 'Demo Applicant', 'İstanbul'),
       ('demo.invitee',   'demo.invitee@example.com',   'scrypt:32768:8:1$example$hash', 'Demo Invitee',   'İstanbul')
RETURNING user_id, username;

INSERT INTO match_participants (match_id, user_id, side, status)
SELECT m.match_id, u.user_id, CASE WHEN u.username = 'demo.applicant' THEN 'home' ELSE 'away' END, 'attended'
FROM users u
CROSS JOIN (SELECT match_id FROM matches
            WHERE status = 'completed' AND end_time < NOW() AND end_time >= NOW() - INTERVAL '7 days'
            ORDER BY end_time DESC LIMIT 1) m
WHERE u.username IN ('demo.applicant', 'demo.invitee');

-- ===================== team_requests (FR-13, FR-14) =====================

-- CREATE: a player applies to a team ('join')
INSERT INTO team_requests (team_id, user_id, request_type, message)
SELECT (SELECT MIN(team_id) FROM teams), user_id, 'join', 'Orta sahada oynarım.'
FROM users WHERE username = 'demo.applicant'
RETURNING request_id, team_id, request_type, status;

-- CREATE: the captain invites a player ('invite'; Flask first checks that the current user is the captain)
INSERT INTO team_requests (team_id, user_id, request_type, message)
SELECT (SELECT MIN(team_id) FROM teams), user_id, 'invite', 'Pazar maçlarına gelir misin?'
FROM users WHERE username = 'demo.invitee'
RETURNING request_id, team_id, request_type, status;

-- READ: a player's pending requests and invitations (inbox)
SELECT tr.request_id, t.name, tr.request_type, tr.message, tr.created_at
FROM team_requests tr
JOIN teams t ON t.team_id = tr.team_id
WHERE tr.user_id = (SELECT user_id FROM users WHERE username = 'demo.invitee')
  AND tr.status = 'pending'
ORDER BY tr.created_at DESC;

-- READ: pending applications to the captain's teams
SELECT tr.request_id, t.name, u.username, tr.message, tr.created_at
FROM team_requests tr
JOIN teams t ON t.team_id = tr.team_id
JOIN users u ON u.user_id = tr.user_id
WHERE t.captain_id = (SELECT captain_id FROM teams WHERE team_id = (SELECT MIN(team_id) FROM teams))
  AND tr.request_type = 'join'
  AND tr.status = 'pending'
ORDER BY t.name, tr.created_at;

-- UPDATE: the captain accepts the application. In Flask these two statements run in their own
-- transaction: if adding the member fails, the request stays pending.
UPDATE team_requests SET status = 'accepted', responded_at = CURRENT_TIMESTAMP
WHERE request_id = (SELECT tr.request_id FROM team_requests tr JOIN users u ON u.user_id = tr.user_id
                    WHERE u.username = 'demo.applicant' AND tr.status = 'pending')
  AND status = 'pending'
RETURNING team_id, user_id, status, responded_at;

INSERT INTO team_members (team_id, user_id)
SELECT tr.team_id, tr.user_id
FROM team_requests tr JOIN users u ON u.user_id = tr.user_id
WHERE u.username = 'demo.applicant' AND tr.status = 'accepted'
RETURNING team_id, user_id, joined_at;

-- UPDATE: the invited player rejects the invitation
UPDATE team_requests SET status = 'rejected', responded_at = CURRENT_TIMESTAMP
WHERE request_id = (SELECT tr.request_id FROM team_requests tr JOIN users u ON u.user_id = tr.user_id
                    WHERE u.username = 'demo.invitee' AND tr.status = 'pending')
  AND status = 'pending'
RETURNING request_id, status, responded_at;

-- CREATE + UPDATE: after the rejection the same player may apply again (only one *pending*
-- request per team and player), then withdraws the new request
INSERT INTO team_requests (team_id, user_id, request_type)
SELECT (SELECT MIN(team_id) FROM teams), user_id, 'join'
FROM users WHERE username = 'demo.invitee'
RETURNING request_id, status;

UPDATE team_requests SET status = 'cancelled', responded_at = CURRENT_TIMESTAMP
WHERE request_id = (SELECT tr.request_id FROM team_requests tr JOIN users u ON u.user_id = tr.user_id
                    WHERE u.username = 'demo.invitee' AND tr.status = 'pending')
  AND status = 'pending'
RETURNING request_id, status;

-- ===================== player_reviews (FR-15, FR-21) =====================

-- CREATE: rate a player after a match. A row is inserted only if the match is completed and
-- ended within the last 7 days; the foreign keys to match_participants reject anyone who did
-- not take part in the match.
INSERT INTO player_reviews (match_id, reviewer_id, reviewed_id, rating, comment)
SELECT m.match_id, a.user_id, b.user_id, 4, 'İyi pas verdi.'
FROM matches m
JOIN match_participants pa ON pa.match_id = m.match_id
JOIN users a ON a.user_id = pa.user_id AND a.username = 'demo.applicant'
JOIN users b ON b.username = 'demo.invitee'
WHERE m.status NOT IN ('pending', 'cancelled')
  AND m.end_time < NOW()
  AND m.end_time >= NOW() - INTERVAL '7 days'
RETURNING review_id, match_id, rating;

INSERT INTO player_reviews (match_id, reviewer_id, reviewed_id, rating, comment)
SELECT m.match_id, a.user_id, b.user_id, 5, NULL
FROM matches m
JOIN match_participants pa ON pa.match_id = m.match_id
JOIN users a ON a.user_id = pa.user_id AND a.username = 'demo.invitee'
JOIN users b ON b.username = 'demo.applicant'
WHERE m.status NOT IN ('pending', 'cancelled')
  AND m.end_time < NOW()
  AND m.end_time >= NOW() - INTERVAL '7 days'
RETURNING review_id, match_id, rating;

-- READ: a player's visible reviews (profile page, 20 per page)
SELECT u.username, r.rating, r.comment, r.created_at
FROM player_reviews r
JOIN users u ON u.user_id = r.reviewer_id
WHERE r.reviewed_id = (SELECT user_id FROM users WHERE username = 'demo.invitee')
  AND NOT r.is_hidden
ORDER BY r.created_at DESC
LIMIT 20 OFFSET 0;

-- READ: a player's average rating (hidden reviews are not counted)
SELECT COUNT(*) AS review_count, ROUND(AVG(rating), 2) AS avg_rating
FROM player_reviews
WHERE reviewed_id = (SELECT user_id FROM users WHERE username = 'demo.invitee')
  AND NOT is_hidden;

-- READ: reviews I have given
SELECT r.review_id, u.username, r.rating, r.comment, r.created_at
FROM player_reviews r
JOIN users u ON u.user_id = r.reviewed_id
WHERE r.reviewer_id = (SELECT user_id FROM users WHERE username = 'demo.applicant')
ORDER BY r.created_at DESC
LIMIT 20 OFFSET 0;

-- UPDATE: edit my review (the reviewer_id condition lets users change only their own reviews)
UPDATE player_reviews SET rating = 5, comment = 'Çok iyi pas verdi.'
WHERE review_id = (SELECT r.review_id FROM player_reviews r JOIN users u ON u.user_id = r.reviewer_id
                   WHERE u.username = 'demo.applicant')
  AND reviewer_id = (SELECT user_id FROM users WHERE username = 'demo.applicant')
RETURNING review_id, rating, comment;

-- READ: moderation list (admin)
SELECT r.review_id, w.username AS reviewer, d.username AS reviewed, r.rating, r.comment, r.is_hidden, r.created_at
FROM player_reviews r
JOIN users w ON w.user_id = r.reviewer_id
JOIN users d ON d.user_id = r.reviewed_id
ORDER BY r.created_at DESC
LIMIT 20 OFFSET 0;

-- UPDATE: admin hides a review (FR-21); hidden reviews disappear from profiles and averages
UPDATE player_reviews SET is_hidden = TRUE
WHERE review_id = (SELECT r.review_id FROM player_reviews r JOIN users u ON u.user_id = r.reviewer_id
                   WHERE u.username = 'demo.invitee')
RETURNING review_id, is_hidden;

SELECT COUNT(*) AS review_count, ROUND(AVG(rating), 2) AS avg_rating
FROM player_reviews
WHERE reviewed_id = (SELECT user_id FROM users WHERE username = 'demo.applicant')
  AND NOT is_hidden;

-- UPDATE: admin hides a message (FR-21; messages is owned by Nurhan Aliyev)
UPDATE messages SET is_hidden = TRUE
WHERE message_id = (SELECT MIN(message_id) FROM messages)
RETURNING message_id, is_hidden;

-- DELETE: delete my review
DELETE FROM player_reviews
WHERE review_id = (SELECT r.review_id FROM player_reviews r JOIN users u ON u.user_id = r.reviewer_id
                   WHERE u.username = 'demo.applicant')
  AND reviewer_id = (SELECT user_id FROM users WHERE username = 'demo.applicant')
RETURNING review_id;

-- DELETE: requests are never deleted by users (they are kept as history); they are removed by
-- ON DELETE CASCADE when the player or the team is deleted
SELECT COUNT(*) AS all_requests,
       COUNT(*) FILTER (WHERE u.username = 'demo.invitee') AS demo_invitee_requests
FROM team_requests tr JOIN users u ON u.user_id = tr.user_id;

DELETE FROM users WHERE username = 'demo.invitee' RETURNING user_id;

SELECT COUNT(*) AS all_requests_after_delete   -- two fewer: the demo player's requests went with them
FROM team_requests;

ROLLBACK;
