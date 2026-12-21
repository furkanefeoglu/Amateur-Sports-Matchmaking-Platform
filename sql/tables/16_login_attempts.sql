-- Table: login_attempts
-- Owner: Furkan Efeoğlu
-- Failed logins per account and IP address (NFR-06). 5 failures in a row from one IP address lock
-- that account for 15 minutes for that IP address only, so nobody can lock another person out
-- from everywhere. Names that do not exist are counted the same way, so the answer does not
-- reveal whether an account exists.
-- account_key is 'user:<user_id>' for an existing account (username and e-mail share one counter)
-- or 'name:<lower-case login name>' when no account has that name.

CREATE TABLE login_attempts (
    account_key     VARCHAR(160) NOT NULL CHECK (account_key ~ '^(user|name):'),
    ip_address      VARCHAR(45)  NOT NULL CHECK (TRIM(ip_address) <> ''),
    failed_count    SMALLINT     NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
    locked_until    TIMESTAMP,
    last_failed_at  TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (account_key, ip_address)
);

-- old rows are removed by age (see app/routes/auth.py)
CREATE INDEX idx_login_attempts_last_failed ON login_attempts (last_failed_at);
