import unittest

from inventory_agent.config import load_secret, load_supabase_credentials


class ConfigTests(unittest.TestCase):
    def test_secret_loader_uses_environment_then_colab_secret(self):
        self.assertEqual(load_secret("TOKEN", {"TOKEN": "environment"}, lambda _name: "colab"), "environment")
        self.assertEqual(load_secret("TOKEN", {}, lambda _name: "colab"), "colab")
        with self.assertRaisesRegex(RuntimeError, "TOKEN"):
            load_secret("TOKEN", {}, lambda _name: None)

    def test_environment_precedes_colab_secrets(self):
        url, key = load_supabase_credentials(
            {"SUPABASE_URL": "env-url", "SUPABASE_KEY": "env-key"},
            lambda name: "secret-" + name,
        )
        self.assertEqual((url, key), ("env-url", "env-key"))

    def test_missing_config_names_only(self):
        with self.assertRaisesRegex(RuntimeError, "SUPABASE_URL, SUPABASE_KEY"):
            load_supabase_credentials({}, lambda _name: None)


try:
    from inventory_agent.tools import create_model_tools
except ImportError as _tools_import_error:
    create_model_tools = None
else:
    _tools_import_error = None


class ToolSchemaTests(unittest.TestCase):
    @unittest.skipIf(create_model_tools is None, "install pinned langchain-core to inspect StructuredTools")
    def test_model_allowlist_and_input_boundaries(self):
        class DummyService:
            pass

        tools = create_model_tools(DummyService())
        self.assertEqual(len(tools), 13)
        names = {tool.name for tool in tools}
        self.assertFalse(any(
            token in name.casefold()
            for name in names for token in ("reset", "clock", "receive", "sql")
        ))
        forbidden = {"client_key", "sql", "budget_override", "quantity_cap_override", "idempotency_key"}
        for tool in tools:
            properties = tool.args_schema.model_json_schema().get("properties", {})
            self.assertTrue(forbidden.isdisjoint(properties), tool.name)
        schema = next(t.args_schema for t in tools if t.name == "create_purchase_order")
        with self.assertRaises(Exception):
            schema.model_validate({"supplier_name": "Desk Essentials", "lines": [{"sku": "PEN", "quantity": 1.5}]})
        eoq_schema = next(t.args_schema for t in tools if t.name == "calculate_eoq")
        self.assertEqual(eoq_schema.model_validate({
            "sku": "PENS-BOX", "exclude_annotated_sale_ids": ["2026-02-14"],
        }).exclude_annotated_sale_ids, ["2026-02-14"])


if __name__ == "__main__":
    unittest.main()
