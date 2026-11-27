# Stage-one migration drafts

These SQL files are **not applied migrations**. The selected Supabase project still
needs a read-only inventory of its existing tables and migration history before any
schema change. Apply DDL and seed data only through Supabase `apply_migration` after
reconciling conflicts; do not run these files through a SQL editor or `psql`.

## Draft contents

1. `stage1_inventory.sql` — the `inventory` and `inventory_checkpoints` schemas,
   exercise tables, constraints, indexes, RLS, and grants.
2. `stage1_langgraph_checkpoint_postgres_3_2_1.sql` — frozen PostgresSaver 3.2.1
   tables and migration level 8. It must be reconciled with existing checkpoint
   tables before applying.
3. `stage1_seed_and_rpc.sql` — deterministic fixtures and the narrow order/reset/
   clock/decision RPCs. It calls `reset_demo('budget')` to initialize the fixture.
4. `stage1_validation.sql` — opt-in integration checks. Its outer exception block
   rolls back all scenario, order, clock, and stock changes.
5. `stage1_sanity.sql` — read-only counts, RLS/privilege, index, checkpoint-version,
   and example-cost queries.

## Applying and recording

After confirming the selected project and reviewing its table/migration inventory,
apply each approved migration with the Supabase `apply_migration` tool. Save every
submitted migration unchanged under `supabase/migrations/` and use the version
returned by Supabase in its filename. Record the exact returned-version-to-filename
mapping in the migration history. Do not invent a version or mark a draft as applied.

PostgreSQL integration tests require an isolated `TEST_DATABASE_URL`,
`RUN_POSTGRES_INTEGRATION=1`, and these migrations applied to that test database.
The test code refuses to use `SUPABASE_DB_URI` as a fallback and compares database
identity when the application URI is present.
