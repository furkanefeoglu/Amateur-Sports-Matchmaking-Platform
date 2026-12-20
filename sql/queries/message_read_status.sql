-- Inspect the receipt table without selecting from it or changing it.
-- A matching name alone is insufficient for ON CONFLICT and cascaded cleanup.
WITH target AS (
    SELECT to_regclass('message_reads') AS id
), columns AS (
    SELECT count(*) AS n,
           max(attnum) FILTER (WHERE attname = 'user_id' AND attnotnull
                              AND atttypid = 'integer'::regtype) AS reader,
           max(attnum) FILTER (WHERE attname = 'message_id' AND attnotnull
                              AND atttypid = 'integer'::regtype) AS message,
           bool_or(attname = 'read_at' AND attnotnull AND atthasdef
                   AND atttypid = 'timestamptz'::regtype) AS has_time
    FROM pg_attribute, target
    WHERE attrelid = target.id AND attnum > 0 AND NOT attisdropped
), keys AS (
    SELECT bool_or(contype = 'p' AND NOT condeferrable
                   AND conkey = ARRAY[c.reader, c.message]) AS primary_ok,
           bool_or(contype = 'f' AND conkey = ARRAY[c.reader]
                   AND confrelid = to_regclass('users') AND confdeltype = 'c'
                   AND confkey = ARRAY[(SELECT a.attnum FROM pg_attribute a
                                    WHERE a.attrelid = confrelid AND a.attname = 'user_id')]) AS reader_ok,
           bool_or(contype = 'f' AND conkey = ARRAY[c.message]
                   AND confrelid = to_regclass('messages') AND confdeltype = 'c'
                   AND confkey = ARRAY[(SELECT a.attnum FROM pg_attribute a
                                    WHERE a.attrelid = confrelid AND a.attname = 'message_id')]) AS message_ok
    FROM pg_constraint, target, columns c
    WHERE conrelid = target.id AND convalidated
)
SELECT target.id IS NOT NULL AS present,
       coalesce(c.n = 3 AND c.has_time AND k.primary_ok AND k.reader_ok AND k.message_ok, false) AS compatible,
       coalesce(has_table_privilege(target.id, 'SELECT'), false) AS readable,
       NOT current_setting('transaction_read_only')::boolean
       AND coalesce(has_table_privilege(target.id, 'INSERT'), false) AS writable
FROM target, columns c, keys k;