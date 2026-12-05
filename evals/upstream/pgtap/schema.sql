-- Disposable two-tenant fixture. Synthetic identifiers only.
-- Run as the database owner in a throwaway database.
create extension if not exists pgtap;

drop table if exists notes, memberships;
drop role if exists authenticated;
drop role if exists anon;
create role authenticated nologin;
create role anon nologin;

create table memberships (
  user_id text not null,
  tenant_id text not null,
  primary key (user_id, tenant_id)
);
create table notes (
  id text primary key,
  tenant_id text not null,
  body text not null
);

insert into memberships values ('user-a', 'tenant-a'), ('user-b', 'tenant-b');
insert into notes values ('note-a', 'tenant-a', 'a body'), ('note-b', 'tenant-b', 'b body');

alter table memberships enable row level security;
alter table notes enable row level security;

-- Test-only claim mechanism: a transaction-local setting stands in for a verified claim.
create policy memberships_self on memberships for select to authenticated
  using (user_id = current_setting('app.user_id', true));

create policy notes_select on notes for select to authenticated
  using (tenant_id in (select tenant_id from memberships));
create policy notes_insert on notes for insert to authenticated
  with check (tenant_id in (select tenant_id from memberships));
create policy notes_update on notes for update to authenticated
  using (tenant_id in (select tenant_id from memberships))
  with check (tenant_id in (select tenant_id from memberships));
create policy notes_delete on notes for delete to authenticated
  using (tenant_id in (select tenant_id from memberships));

grant select on memberships to authenticated;
grant select, insert, update, delete on notes to authenticated;
-- anon deliberately receives no grants.
