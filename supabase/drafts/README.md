# Stage-one SQL drafts and checks

The live project was inspected before changes: its `public`, `inventory`, and
`inventory_checkpoints` schemas had no exercise tables and no project migrations.
The four applied migrations and the returned-version mapping are in
`supabase/migrations/README.md`. Historical unapplied starter files are preserved in
`legacy_unapplied/`; do not use them as migrations.

## Draft contents

1. `stage1_inventory.sql` — draft for inventory schemas, exercise tables,
   constraints, RLS, and grants. Applied SQL is stored in `../migrations/`.
2. `stage1_langgraph_checkpoint_postgres_3_2_1.sql` — checkpoint tables frozen at
   package migration level 8, with RLS forced and private-schema grants.
3. `stage1_seed_and_rpc.sql` — deterministic fixtures and the narrow order/reset/
   clock/decision RPCs. It calls `inventory_reset_demo('budget')` to initialize.
4. `stage1_foreign_key_indexes.sql` — advisor follow-up indexes, applied as the
   fourth migration.
5. `stage1_validation.sql` — rollback-only order, idempotency, clock, and receipt
   checks. It was run on the selected project and its test mutations rolled back.
6. `stage1_sanity.sql` — read-only fixture, RLS/privilege, index, checkpoint-version,
   and example-cost queries. For MCP output, run each SELECT separately.

## Applying and recording

If rebuilding this exercise in another project, inspect that project's schema first.
Apply DDL and seeds only through the Supabase `apply_migration` tool, save each
submitted SQL unchanged, then record the version returned by Supabase in its filename
and migration history. Never invent a version or mark a draft as applied.

PostgreSQL integration tests require an isolated `TEST_DATABASE_URL`,
`RUN_POSTGRES_INTEGRATION=1`, and these migrations applied to that test database.
The test code refuses to use `SUPABASE_DB_URI` as a fallback and compares database
identity when the application URI is present.
