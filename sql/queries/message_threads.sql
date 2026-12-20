-- Visible conversation rows for one signed-in reader, FR-17/18.
-- Retain outgoing and pre-membership posts here so the position in the original
-- conversation (newest first, 20 per page) is correct. Only incoming rows count.
SELECT m.message_id, m.sent_at, 'team' AS kind, t.team_id AS target, t.name AS title,
       m.sender_id IS DISTINCT FROM %(uid)s AND m.sent_at >= tm.joined_at AS incoming
FROM team_members tm
JOIN teams t ON t.team_id = tm.team_id
JOIN messages m ON m.team_id = tm.team_id
WHERE tm.user_id = %(uid)s AND NOT m.is_hidden

UNION ALL

SELECT m.message_id, m.sent_at, 'match', a.match_id, a.title,
       m.sender_id IS DISTINCT FROM %(uid)s AND m.sent_at >= mp.joined_at
FROM match_participants mp
JOIN matches a ON a.match_id = mp.match_id
JOIN messages m ON m.match_id = mp.match_id
WHERE mp.user_id = %(uid)s AND NOT m.is_hidden

UNION ALL

SELECT m.message_id, m.sent_at,
       CASE WHEN m.sender_id IS NULL OR m.recipient_id IS NULL THEN 'archived' ELSE 'direct' END,
       CASE WHEN m.recipient_id = %(uid)s THEN m.original_sender_id ELSE m.original_recipient_id END,
       COALESCE(peer.username, 'Deleted user #' ||
           CASE WHEN m.recipient_id = %(uid)s THEN m.original_sender_id ELSE m.original_recipient_id END),
       m.recipient_id = %(uid)s AND m.sender_id IS DISTINCT FROM %(uid)s
FROM messages m
LEFT JOIN users peer ON peer.user_id =
    CASE WHEN m.recipient_id = %(uid)s THEN m.sender_id ELSE m.recipient_id END
WHERE m.original_recipient_id IS NOT NULL AND NOT m.is_hidden
  AND (m.recipient_id = %(uid)s OR m.sender_id = %(uid)s)