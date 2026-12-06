-- Synthetic sample. Every statement is a pattern migration_lint.py reports;
-- the table and column names are invented.
BEGIN;

-- No lock_timeout before the first ALTER TABLE, and a volatile default.
ALTER TABLE orders ADD COLUMN public_id uuid DEFAULT gen_random_uuid();
ALTER TABLE orders ADD COLUMN region text NOT NULL;
ALTER TABLE orders ALTER COLUMN customer_id SET NOT NULL;

ALTER TABLE orders
    ADD CONSTRAINT orders_customer_fk FOREIGN KEY (customer_id) REFERENCES customers (id);
ALTER TABLE orders ADD CONSTRAINT orders_total_positive CHECK (total_cents >= 0) NOT VALID;
ALTER TABLE orders VALIDATE CONSTRAINT orders_total_positive;
ALTER TABLE orders ADD CONSTRAINT orders_reference_key UNIQUE (reference);

ALTER TABLE orders ALTER COLUMN total_cents TYPE bigint;
ALTER TABLE orders DROP COLUMN legacy_note;
ALTER TABLE orders RENAME COLUMN state TO status;

CREATE INDEX orders_created_at_idx ON orders (created_at);
CREATE INDEX CONCURRENTLY orders_status_idx ON orders (status);
DROP INDEX orders_old_idx;

UPDATE orders SET region = 'unknown';
TRUNCATE order_events;

COMMIT;

VACUUM FULL orders;
REINDEX TABLE orders;
