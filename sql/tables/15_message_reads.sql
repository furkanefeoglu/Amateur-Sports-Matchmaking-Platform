-- Nurhan Aliyev, FR-17/18. A board post can be read by many different players.
-- Missing rows mean "not read". No existing message, account or trigger is changed.
CREATE TABLE IF NOT EXISTS message_reads (
    user_id     INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    message_id  INTEGER NOT NULL REFERENCES messages(message_id) ON DELETE CASCADE,
    read_at     TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, message_id)
);

-- The primary key covers lookups by reader. This index covers message deletion.
CREATE INDEX IF NOT EXISTS idx_message_reads_message ON message_reads (message_id);