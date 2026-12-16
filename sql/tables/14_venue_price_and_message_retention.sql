-- Nurhan Aliyev: Q-02 and FR-17/18 review corrections.
-- A separate venue-owned snapshot table; no columns or constraints added to matches.
-- The trigger on matches is the integration hook; coordinate with its owner before merging.
CREATE TABLE venue_booking_prices (
    match_id INTEGER PRIMARY KEY REFERENCES matches(match_id) ON DELETE CASCADE,
    booked_hourly_price NUMERIC(10,2) NOT NULL CHECK (booked_hourly_price >= 0 AND booked_hourly_price <> 'NaN'::numeric),
    booked_price_is_estimated BOOLEAN NOT NULL DEFAULT FALSE
);
-- Legacy prices cannot be reconstructed; preserve the current rate once and flag it.
INSERT INTO venue_booking_prices (match_id, booked_hourly_price, booked_price_is_estimated)
SELECT m.match_id, v.hourly_price, TRUE FROM matches m JOIN venues v USING (venue_id);

CREATE FUNCTION capture_venue_booking_price() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE rate NUMERIC(10,2);
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.venue_id = OLD.venue_id THEN
            RETURN NEW;
        END IF;
        IF OLD.status NOT IN ('pending', 'open', 'full') OR OLD.start_time <= CURRENT_TIMESTAMP THEN
            RAISE EXCEPTION 'Cannot reprice a past or closed match' USING ERRCODE = '23514';
        END IF;
    END IF;
    SELECT hourly_price INTO STRICT rate FROM venues WHERE venue_id = NEW.venue_id FOR SHARE;
    INSERT INTO venue_booking_prices (match_id, booked_hourly_price, booked_price_is_estimated)
    VALUES (NEW.match_id, rate, FALSE)
    ON CONFLICT (match_id) DO UPDATE SET booked_hourly_price = EXCLUDED.booked_hourly_price,
        booked_price_is_estimated = FALSE;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_venue_booking_price AFTER INSERT OR UPDATE OF venue_id ON matches
FOR EACH ROW EXECUTE FUNCTION capture_venue_booking_price();

-- Retain message bodies after either account is deleted. Original numeric IDs are
-- historical identifiers, not foreign keys; no deleted username is retained here.
ALTER TABLE messages ADD COLUMN original_sender_id INTEGER,
                     ADD COLUMN original_recipient_id INTEGER;
UPDATE messages SET original_sender_id = sender_id, original_recipient_id = recipient_id;
ALTER TABLE messages ALTER COLUMN original_sender_id SET NOT NULL,
    ALTER COLUMN sender_id DROP NOT NULL,
    DROP CONSTRAINT messages_sender_id_fkey,
    DROP CONSTRAINT messages_recipient_id_fkey,
    DROP CONSTRAINT ck_messages_one_target,
    ADD CONSTRAINT messages_sender_id_fkey FOREIGN KEY (sender_id) REFERENCES users(user_id) ON DELETE SET NULL,
    ADD CONSTRAINT messages_recipient_id_fkey FOREIGN KEY (recipient_id) REFERENCES users(user_id) ON DELETE SET NULL,
    ADD CONSTRAINT ck_messages_one_target CHECK (num_nonnulls(match_id, team_id, original_recipient_id) = 1),
    ADD CONSTRAINT ck_messages_sender_identity CHECK (sender_id IS NULL OR sender_id = original_sender_id),
    ADD CONSTRAINT ck_messages_recipient_identity CHECK (recipient_id IS NULL OR (original_recipient_id IS NOT NULL AND recipient_id = original_recipient_id));

CREATE FUNCTION capture_message_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.sender_id IS NULL THEN
            RAISE EXCEPTION 'New messages require a sender' USING ERRCODE = '23502';
        END IF;
        NEW.original_sender_id := NEW.sender_id;
        NEW.original_recipient_id := NEW.recipient_id;
    ELSIF NEW.original_sender_id IS DISTINCT FROM OLD.original_sender_id
       OR NEW.original_recipient_id IS DISTINCT FROM OLD.original_recipient_id THEN
        RAISE EXCEPTION 'Historical message identities cannot be changed' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_message_identity BEFORE INSERT OR UPDATE ON messages
FOR EACH ROW EXECUTE FUNCTION capture_message_identity();
CREATE INDEX idx_messages_archived_recipient ON messages (sender_id, original_recipient_id, sent_at DESC, message_id DESC)
    WHERE recipient_id IS NULL AND original_recipient_id IS NOT NULL;
CREATE INDEX idx_messages_archived_sender ON messages (recipient_id, original_sender_id, sent_at DESC, message_id DESC)
    WHERE sender_id IS NULL AND recipient_id IS NOT NULL;
