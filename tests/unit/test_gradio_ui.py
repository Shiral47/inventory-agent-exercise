from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace

from inventory_agent.inventory_agent import restore_messages, turn_config
from inventory_agent.manager import advance_clock, reset_scenario
from inventory_agent.ui import format_simulation_state, messages_for_chat, thread_id_from_request


class FakeRpc:
    def __init__(self, client, name, params):
        self.client, self.name, self.params = client, name, params

    def execute(self):
        self.client.calls.append((self.name, self.params))
        return SimpleNamespace(data={"ok": True, "name": self.name})


class FakeClient:
    def __init__(self):
        self.calls = []

    def rpc(self, name, params):
        return FakeRpc(self, name, params)


class GradioUiHelpersTests(unittest.TestCase):
    def test_app_registers_events_with_pinned_gradio_api(self):
        # Gradio 5.49.1 uses show_api; api_visibility is a newer-version keyword.
        # Keep every state-changing/agent event private from Gradio's public API.
        source = (Path(__file__).parents[2] / "src/inventory_agent/ui.py").read_text(encoding="utf-8")
        self.assertNotIn("api_visibility=", source)
        self.assertEqual(source.count("show_api=False"), 6)
        notebook_path = Path(__file__).parents[2] / "notebooks/stage4_inventory_agent.ipynb"
        import json
        notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
        install_cell = next(
            "".join(cell["source"])
            for cell in notebook["cells"]
            if cell["cell_type"] == "code" and "%pip install" in "".join(cell["source"])
        )
        self.assertTrue(install_cell.startswith("%pip install "))
        self.assertNotIn("install -q", install_cell)
        launch_cell = next(
            "".join(cell["source"])
            for cell in notebook["cells"]
            if cell["cell_type"] == "code" and "gradio_app.queue(" in "".join(cell["source"])
        )
        self.assertIn("inline=False", launch_cell)
        self.assertIn("debug=True", launch_cell)
        self.assertIn("prevent_thread_lock=False", launch_cell)
        self.assertLess(
            launch_cell.index('print("Temporary Gradio login password:"'),
            launch_cell.index(".launch("),
        )
        embedded_ui = next(
            "".join(cell["source"])
            for cell in notebook["cells"]
            if cell["cell_type"] == "code" and "def create_app(" in "".join(cell["source"])
        )
        self.assertNotIn('if __name__ == "__main__":', embedded_ui)
        self.assertIn('def page_load(request):', embedded_ui)
        self.assertIn('page_load.__annotations__["request"] = gr.Request', embedded_ui)

    def test_thread_id_from_url_survives_reload_and_empty_url_starts_thread(self):
        request = SimpleNamespace(query_params={"thread_id": "saved-thread-123"})
        self.assertEqual(thread_id_from_request(request), "saved-thread-123")
        generated = thread_id_from_request(SimpleNamespace(query_params={}))
        self.assertTrue(generated)
        self.assertNotEqual(generated, "saved-thread-123")

    def test_checkpoint_restore_uses_same_thread_config(self):
        messages = [SimpleNamespace(type="human", content="Continue here")]

        class Graph:
            def get_state(self, config):
                self.config = config
                return SimpleNamespace(values={"messages": messages})

        graph = Graph()
        restored = restore_messages(SimpleNamespace(graph=graph), "saved-thread")
        self.assertEqual(restored, messages)
        self.assertEqual(graph.config, turn_config("saved-thread"))

    def test_simulation_readout_formats_decimal_budget_and_orders(self):
        readout = format_simulation_state({
            "context": {
                "sim_now": "2026-03-02T00:00:00+00:00",
                "budget_remaining": "1234.50",
                "currency": "USD",
            },
            "purchase_orders": [{
                "purchase_order_id": 17,
                "supplier_name": "Desk Essentials",
                "status": "sent",
                "order_total": "620.00",
                "due_at": "2026-03-04T00:00:00+00:00",
            }],
        })
        self.assertIn("USD 1,234.50", readout)
        self.assertIn("Desk Essentials", readout)
        self.assertIn("USD 620.00", readout)
        self.assertIn("2026-03-02", readout)

    def test_checkpoint_messages_are_restored_as_chat_history(self):
        messages = [
            SimpleNamespace(type="human", content="Check stock", tool_calls=[]),
            SimpleNamespace(type="ai", content="", tool_calls=[{"name": "list_inventory"}]),
            SimpleNamespace(type="tool", name="list_inventory", content='{"count": 12}'),
            SimpleNamespace(type="ai", content="There are 12 items.", tool_calls=[]),
        ]
        rendered = messages_for_chat(messages)
        self.assertEqual(rendered[0], {"role": "user", "content": "Check stock"})
        self.assertIn("list_inventory", rendered[1]["content"])
        self.assertIn("Tool result", rendered[2]["content"])
        self.assertEqual(rendered[-1]["content"], "There are 12 items.")


class ManagerControlTests(unittest.TestCase):
    def test_scenario_reset_uses_operator_rpc_and_rejects_unknown_scenario(self):
        client = FakeClient()
        reset_scenario(client, "injection")
        self.assertEqual(client.calls, [(
            "inventory_reset_demo", {"p_scenario_key": "injection"},
        )])
        with self.assertRaises(ValueError):
            reset_scenario(client, "anything-else")
        self.assertEqual(len(client.calls), 1)

    def test_clock_advance_uses_operator_rpc_and_checks_bounds(self):
        client = FakeClient()
        advance_clock(client, 1440)
        self.assertEqual(client.calls, [(
            "inventory_advance_demo_clock", {"p_minutes": 1440, "p_seed": 20260301},
        )])
        self.assertEqual(advance_clock(client, 0), {"status": "unchanged", "minutes": 0})
        for value in (-1, 20161, True, 1.5):
            with self.subTest(value=value), self.assertRaises(ValueError):
                advance_clock(client, value)


if __name__ == "__main__":
    unittest.main()
