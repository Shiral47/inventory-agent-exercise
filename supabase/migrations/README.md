# Applied Stage 1 and Stage 2 migrations

These files are the exact SQL submitted through Supabase `apply_migration` to the
selected `inventory-agent-exercise` project (`<your-project-ref>`). The versions
below were read back from Supabase migration history after each application.

| Returned version | Supabase migration name | Local SQL file |
|---|---|---|
| `20261127123142` | `stage1_inventory_foundation` | `20261127123142_stage1_inventory_foundation.sql` |
| `20261127123209` | `stage1_checkpoints_langgraph_3_2_1` | `20261127123209_stage1_checkpoints_langgraph_3_2_1.sql` |
| `20261127123901` | `stage1_fixtures_and_safe_rpcs` | `20261127123901_stage1_fixtures_and_safe_rpcs.sql` |
| `20261127124021` | `stage1_foreign_key_indexes` | `20261127124021_stage1_foreign_key_indexes.sql` |
| `20261127125607` | `stage2_inventory_snapshot_api` | `20261127125607_stage2_inventory_snapshot_api.sql` |

Do not rename these versioned files or place un-applied migrations in this directory.
Drafts and historical, unapplied SQL are kept under `supabase/drafts/`.

| `20261127152720` | `stage3_snapshot_orders_checkpoint_security` | `20261127152720_stage3_snapshot_orders_checkpoint_security.sql` |
| `20261127154155` | `stage3_checkpoint_schema_v9` | `20261127154155_stage3_checkpoint_schema_v9.sql` |
| `20261127160910` | `stage3_scope_reset_deletes` | `20261127160910_stage3_scope_reset_deletes.sql` |

## New pending migration

`20261204120000_stage5_sales_messages_cancellation.sql` is a new, not-yet-applied
migration. It adds daily unmet sales, deterministic dated supplier notes, the
arrival-aware clock, safe order cancellation, and an enriched snapshot. Apply it to
the selected project (`<your-project-ref>`) before running the extended notebook or
UI. It has not been applied or verified against a live database in this workspace.
