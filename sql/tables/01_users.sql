-- Table: users
-- Owner: Furkan Efeoğlu
-- Registered accounts of players, organizers, team captains and admins.
-- Requirements: FR-01, FR-02, FR-16, NFR-01, NFR-06

CREATE TABLE users (
    user_id             SERIAL       PRIMARY KEY,
    username            VARCHAR(30)  NOT NULL UNIQUE
                        CHECK (username ~ '^[A-Za-z0-9][A-Za-z0-9_.]{2,29}$'),  -- starts with a letter or digit
    email               VARCHAR(100) NOT NULL UNIQUE
                        CHECK (email = LOWER(TRIM(email)) AND email LIKE '_%@_%._%'),  -- stored trimmed, lower case
    password_hash       VARCHAR(255) NOT NULL,          -- salted hash, never the plain password
    full_name           VARCHAR(100) NOT NULL CHECK (TRIM(full_name) <> ''),
    city                VARCHAR(50)  NOT NULL CHECK (TRIM(city) <> ''),
    birth_date          DATE,
    bio                 TEXT         CHECK (bio IS NULL OR CHAR_LENGTH(bio) <= 500),
    role                VARCHAR(10)  NOT NULL DEFAULT 'user'
                        CHECK (role IN ('user', 'admin')),
    is_active           BOOLEAN      NOT NULL DEFAULT TRUE,     -- FALSE = suspended by an admin (FR-16)
    failed_login_count  SMALLINT     NOT NULL DEFAULT 0
                        CHECK (failed_login_count >= 0),        -- consecutive failed logins (NFR-06)
    locked_until        TIMESTAMP,                              -- set for 15 minutes after 5 failed logins
    created_at          TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    -- a birth date cannot be in the future (before the registration date) or unrealistically old
    CHECK (birth_date IS NULL OR (birth_date >= DATE '1900-01-01' AND birth_date < created_at::date))
);

-- usernames are unique without regard to case: "Demo" and "demo" cannot both exist
CREATE UNIQUE INDEX uq_users_username_lower ON users (LOWER(username));
