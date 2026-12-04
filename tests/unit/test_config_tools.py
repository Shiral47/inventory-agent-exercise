import unittest
from types import ModuleType
from unittest.mock import patch

from inventory_agent.config import create_supabase_client, load_secret, load_supabase_credentials


class ConfigTests(unittest.TestCase):
    def test_supabase_client_uses_public_sync_options_without_persisting_session(self):
        supabase_module = ModuleType("supabase")
        captured = {}

        class SyncClientOptions:
            def __init__(self, **values):
                captured["options"] = values
                self.__dict__.update(values)
                self.storage = None

        def fake_create_client(url, key, options):
            captured["credentials"] = (url, key)
            return "client"

        supabase_module.ClientOptions = SyncClientOptions
        supabase_module.create_client = fake_create_client
        with patch.dict("sys.modules", {"supabase": supabase_module}), patch.dict(
            "os.environ", {"SUPABASE_URL": "https://example.invalid", "SUPABASE_KEY": "test-key"}
        ):
            self.assertEqual(create_supabase_client(), "client")

        self.assertEqual(captured["credentials"], ("https://example.invalid", "test-key"))
        self.assertFalse(captured["options"]["auto_refresh_token"])
        self.assertFalse(captured["options"]["persist_session"])
        self.assertEqual(captured["options"]["postgrest_client_timeout"], 15)
        self.assertEqual(captured["options"]["schema"], "public")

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
        self.assertEqual(len(tools), 14)
        names = {tool.name for tool in tools}
        self.assertFalse(any(
            token in name.casefold()
            for name in names for token in ("reset", "clock", "receive", "sql")
        ))
        forbidden = {"client_key", "sql", "budget_override", "quantity_cap_override", "idempotency_key"}
        for tool in tools:
            properties = tool.args_schema.model_json_schema().get("properties", {})
            self.assertTrue(forbidden.isdisjoint(properties), tool.name)
        cancel = next(t for t in tools if t.name == "cancel_purchase_order")
        self.assertEqual(set(cancel.args_schema.model_json_schema()["properties"]), {"purchase_order_id"})
        schema = next(t.args_schema for t in tools if t.name == "create_purchase_order")
        with self.assertRaises(Exception):
            schema.model_validate({"supplier_name": "Desk Essentials", "lines": [{"sku": "PEN", "quantity": 1.5}]})
        eoq_schema = next(t.args_schema for t in tools if t.name == "calculate_eoq")
        self.assertEqual(eoq_schema.model_validate({
            "sku": "PENS-BOX", "exclude_annotated_sale_ids": ["2026-02-14"],
        }).exclude_annotated_sale_ids, ["2026-02-14"])


if __name__ == "__main__":
    unittest.main()
