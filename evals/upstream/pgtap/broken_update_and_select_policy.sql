-- Planted defect 3: defect 2 plus a SELECT policy that shows every row.
-- Now cross-tenant reads leak and the tenant reassignment goes through.
drop policy notes_update on notes;
create policy notes_update on notes for update to authenticated
  using (tenant_id in (select tenant_id from memberships))
  with check (true);
drop policy notes_select on notes;
create policy notes_select on notes for select to authenticated
  using (true);
