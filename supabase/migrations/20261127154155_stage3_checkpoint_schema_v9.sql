-- Frozen langgraph-checkpoint-postgres 3.2.1 migration 9.
-- Applied once through Supabase migrations; runtime notebooks only verify v=9.
alter table inventory_checkpoints.checkpoint_writes
  add column if not exists task_path text not null default '';

insert into inventory_checkpoints.checkpoint_migrations(v)
values (9)
on conflict (v) do nothing;
