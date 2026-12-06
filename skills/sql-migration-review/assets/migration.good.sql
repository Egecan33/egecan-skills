-- Synthetic sample: the same changes as migration.bad.sql in a form that
-- keeps locks short. No BEGIN: run it with the migration tool's transaction
-- wrapper off, because the CONCURRENTLY statements cannot run inside one.
-- The table and column names are invented.
SET lock_timeout = '5s';

-- A new table is empty, so plain indexes and constraints on it are fine.
CREATE TABLE order_notes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id bigint NOT NULL,
    body text NOT NULL
);
CREATE INDEX order_notes_order_id_idx ON order_notes (order_id);

-- Constant default: metadata-only since PostgreSQL 11.
ALTER TABLE orders ADD COLUMN region text NOT NULL DEFAULT 'unknown';
ALTER TABLE orders ADD COLUMN public_id uuid;

-- Constraints arrive NOT VALID and are validated as separate statements.
ALTER TABLE orders
    ADD CONSTRAINT orders_customer_fk FOREIGN KEY (customer_id) REFERENCES customers (id) NOT VALID;
ALTER TABLE orders VALIDATE CONSTRAINT orders_customer_fk;

-- NOT NULL through a validated check, so SET NOT NULL skips its scan (12+).
ALTER TABLE orders ADD CONSTRAINT orders_customer_present CHECK (customer_id IS NOT NULL) NOT VALID;
ALTER TABLE orders VALIDATE CONSTRAINT orders_customer_present;
ALTER TABLE orders ALTER COLUMN customer_id SET NOT NULL;
ALTER TABLE orders DROP CONSTRAINT orders_customer_present;

-- Indexes are built and dropped without blocking writes.
CREATE INDEX CONCURRENTLY orders_created_at_idx ON orders (created_at);
CREATE UNIQUE INDEX CONCURRENTLY orders_reference_idx ON orders (reference);
ALTER TABLE orders ADD CONSTRAINT orders_reference_key UNIQUE USING INDEX orders_reference_idx;
DROP INDEX CONCURRENTLY orders_old_idx;
REINDEX INDEX CONCURRENTLY orders_status_idx;

-- One batch of a backfill; the rest run outside the migration.
UPDATE orders SET public_id = gen_random_uuid() WHERE id BETWEEN 1 AND 10000 AND public_id IS NULL;
