-- Planted defect 2: the UPDATE policy accepts any new row. On its own this is
-- masked here: PostgreSQL also applies the SELECT policy to the new row of an
-- UPDATE that reads the table, so the tenant reassignment is still rejected.
drop policy notes_update on notes;
create policy notes_update on notes for update to authenticated
  using (tenant_id in (select tenant_id from memberships))
  with check (true);
