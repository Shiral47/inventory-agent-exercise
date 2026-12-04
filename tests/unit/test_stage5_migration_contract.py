from pathlib import Path
import re
import unittest


ROOT = Path(__file__).parents[2]
MIGRATION = ROOT / "supabase/migrations/20261204153654_stage5_sales_messages_cancellation.sql"


class Stage5MigrationContractTests(unittest.TestCase):
    def test_schema_and_data_rule_changes_are_in_a_new_migration(self):
        sql = MIGRATION.read_text(encoding="utf-8").lower()
        self.assertIn("add column unmet_quantity", sql)
        self.assertIn("inventory_advance_demo_clock", sql)
        self.assertIn("inventory_cancel_order", sql)
        self.assertIn("status in ('draft','sent','received','cancelled')", sql)
        self.assertIn("inventory_receive_due_orders", sql)
        self.assertIn("interval '1 day' - interval '1 microsecond'", sql)
        self.assertIn("md5(concat_ws", sql)
        self.assertIn("untrusted evidence", sql)
        self.assertNotRegex(sql, r"update\s+(?:inventory\.)?suppliers\b")
        self.assertNotRegex(sql, r"update\s+(?:inventory\.)?supplier_products\b")
        self.assertRegex(sql, r"revoke all on function public\.inventory_cancel_order\(bigint\) from public,anon,authenticated")
        self.assertRegex(sql, r"grant execute on function public\.inventory_cancel_order\(bigint\) to service_role")

    def test_cancel_tool_is_narrow_and_manager_operations_are_not_model_tools(self):
        source = (ROOT / "src/inventory_agent/tools.py").read_text(encoding="utf-8")
        self.assertIn('("cancel_purchase_order"', source)
        self.assertNotRegex(source, r'\("(?:reset_scenario|advance_clock|inventory_reset_demo|inventory_advance_demo_clock|execute_sql|run_sql)"')
        self.assertNotIn("inventory_cancel_order", source.replace('("cancel_purchase_order"', ""))


if __name__ == "__main__":
    unittest.main()
