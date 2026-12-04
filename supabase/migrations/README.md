# Supabase migrations

These migration versions have been applied to the configured Supabase project.
The Stage 5 version was confirmed in Supabase migration history after applying
the SQL. Keep the filename aligned with that recorded version so migration tools
do not treat it as a second, pending change.

| Version | Name | File |
| --- | --- | --- |
| 20261127123142 | stage1_inventory_foundation | 20261127123142_stage1_inventory_foundation.sql |
| 20261127123209 | stage1_checkpoints_langgraph_3_2_1 | 20261127123209_stage1_checkpoints_langgraph_3_2_1.sql |
| 20261127123901 | stage1_fixtures_and_safe_rpcs | 20261127123901_stage1_fixtures_and_safe_rpcs.sql |
| 20261127124021 | stage1_foreign_key_indexes | 20261127124021_stage1_foreign_key_indexes.sql |
| 20261127125607 | stage2_inventory_snapshot_api | 20261127125607_stage2_inventory_snapshot_api.sql |
| 20261127152720 | stage3_snapshot_orders_checkpoint_security | 20261127152720_stage3_snapshot_orders_checkpoint_security.sql |
| 20261127154155 | stage3_checkpoint_schema_v9 | 20261127154155_stage3_checkpoint_schema_v9.sql |
| 20261127160910 | stage3_scope_reset_deletes | 20261127160910_stage3_scope_reset_deletes.sql |
| 20261204153654 | stage5_sales_messages_cancellation | 20261204153654_stage5_sales_messages_cancellation.sql |

Use `<your-project-ref>` in examples and documentation. Never store project keys,
database passwords, or other credentials in migration files or source control.
