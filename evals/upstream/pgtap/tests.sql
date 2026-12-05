-- pgTAP tenant-isolation matrix. Everything runs in one transaction and is rolled back.
begin;
select plan(17);

-- Administration control: the owner bypasses RLS, so this is not isolation evidence.
select is((select count(*)::integer from notes), 2, 'owner connection sees both tenants');

-- authenticated / member A
set local role authenticated;
select set_config('app.user_id', 'user-a', true);
select is(current_user::text, 'authenticated', 'assertions run under the restricted role');
select results_eq(
  $$select id from notes where tenant_id = 'tenant-a' order by id$$,
  $$values ('note-a'::text)$$,
  'member A: own tenant has a visible positive control');
select is((select count(*)::integer from notes where tenant_id = 'tenant-b'), 0,
  'member A: other tenant is invisible');
select lives_ok($$insert into notes values ('note-a2', 'tenant-a', 'new')$$,
  'member A: insert into own tenant succeeds');
select throws_ok($$insert into notes values ('note-x', 'tenant-b', 'forged')$$, '42501',
  'new row violates row-level security policy for table "notes"',
  'member A: insert with forged tenant is rejected');
select results_eq(
  $$update notes set body = 'edited' where id = 'note-a' returning id, tenant_id$$,
  $$values ('note-a'::text, 'tenant-a'::text)$$,
  'member A: own-tenant update succeeds');
select throws_ok($$update notes set tenant_id = 'tenant-b' where id = 'note-a'$$, '42501',
  'new row violates row-level security policy for table "notes"',
  'member A: reassigning a note to tenant B is rejected');
select is_empty($$update notes set body = 'defaced' where id = 'note-b' returning id$$,
  'member A: update of a tenant B row affects zero rows');
select is_empty($$delete from notes where tenant_id = 'tenant-b' returning id$$,
  'member A: delete of tenant B rows affects zero rows');
select results_eq($$delete from notes where id = 'note-a2' returning id$$,
  $$values ('note-a2'::text)$$, 'member A: own-tenant delete succeeds');

-- authenticated / member B
select set_config('app.user_id', 'user-b', true);
select results_eq($$select id from notes order by id$$, $$values ('note-b'::text)$$,
  'member B: sees only tenant B rows');

-- authenticated / nonmember
select set_config('app.user_id', 'user-x', true);
select is_empty($$select id from notes$$, 'nonmember: sees nothing');
select throws_ok($$insert into notes values ('note-y', 'tenant-a', 'x')$$, '42501',
  'new row violates row-level security policy for table "notes"',
  'nonmember: insert is rejected');

-- anon has no grants at all: an error, not an empty set.
reset role;
set local role anon;
select throws_ok($$select id from notes$$, '42501', 'permission denied for table notes',
  'anon: select fails on missing grant');

-- Post-state, observed as the owner again.
reset role;
select results_eq(
  $$select id, tenant_id from notes order by id$$,
  $$values ('note-a'::text, 'tenant-a'::text), ('note-b', 'tenant-b')$$,
  'post-state: no row changed tenant and no row was added or removed');
select is((select body from notes where id = 'note-b'), 'b body',
  'post-state: tenant B row body is untouched');

select * from finish();
rollback;
