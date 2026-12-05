-- Planted defect 1: the INSERT policy accepts any new row, so a member can
-- write a note into another tenant. Apply after schema.sql.
drop policy notes_insert on notes;
create policy notes_insert on notes for insert to authenticated
  with check (true);
