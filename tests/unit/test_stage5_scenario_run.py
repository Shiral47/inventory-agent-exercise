from __future__ import annotations

import json
import unittest
from datetime import date, timedelta
from types import SimpleNamespace

from langchain_core.messages import AIMessage

from inventory_agent.manager import advance_clock
from inventory_agent.service import InventoryService
from inventory_agent.simulation import generate_supplier_messages, simulate_sales_days
from inventory_agent.stage3 import build_inventory_graph
from inventory_agent.tools import create_model_tools


class ScenarioRpc:
    def __init__(self, client, name, params):
        self.client, self.name, self.params = client, name, params

    def execute(self):
        client, name, params = self.client, self.name, self.params
        snapshot = client.snapshot
        if name == "inventory_snapshot":
            data = snapshot
        elif name == "inventory_advance_demo_clock":
            old = date.fromisoformat(snapshot["context"]["sim_now"][:10])
            target = old + timedelta(days=params["p_minutes"] // 1440)
            paper = snapshot["inventory"][0]
            rows, paper["on_hand"] = simulate_sales_days(
                old, target, paper["on_hand"], 20,
            )
            snapshot["sales_history"].extend({
                "sku": "PAPER-A4", "product_id": 1,
                "sale_id": row["sale_date"].isoformat(),
                "sale_date": row["sale_date"].isoformat(),
                "quantity": row["quantity"], "unmet_quantity": row["unmet_quantity"],
                "annotation": None,
            } for row in rows)
            messages = generate_supplier_messages(
                old, target, params["p_seed"], "budget", snapshot["supplier_options"],
            )
            snapshot["supplier_messages"].extend(messages)
            for offer in snapshot["supplier_options"]:
                overrides = [
                    row["lead_time_days_override"] for row in messages
                    if row["supplier_id"] == offer["supplier_id"]
                    and offer["sku"] in row["affected_skus"]
                    and row["lead_time_days_override"] is not None
                ]
                offer["effective_lead_time_days"] = max(
                    [offer["lead_time_days"], *overrides],
                )
            snapshot["context"]["sim_now"] = f"{target.isoformat()}T00:00:00+00:00"
            data = snapshot["context"]["sim_now"]
        elif name == "inventory_cancel_order":
            order_id = params["p_purchase_order_id"]
            for order in snapshot["purchase_orders"]:
                if order["purchase_order_id"] == order_id:
                    order["status"] = "cancelled"
            snapshot["sent_orders"] = [
                order for order in snapshot["sent_orders"]
                if order["purchase_order_id"] != order_id
            ]
            snapshot["inventory"][0]["cap_committed"] = 0
            data = {"purchase_order_id": order_id, "status": "cancelled"}
        elif name == "inventory_record_agent_decision":
            client.decision = params["p_decision"]
            data = 1
        else:
            raise AssertionError(f"unexpected RPC: {name}")
        return SimpleNamespace(data=data)


class ScenarioClient:
    def __init__(self):
        history_start = date(2025, 12, 4)
        sales = []
        for offset in range((date(2026, 3, 1) - history_start).days):
            day = history_start + timedelta(days=offset)
            sales.append({
                "sku": "PAPER-A4", "product_id": 1, "sale_id": day.isoformat(),
                "sale_date": day.isoformat(), "quantity": 20,
                "unmet_quantity": 0, "annotation": None,
            })
        offers = [
            {"supplier_id": 2, "supplier_name": "North", "product_id": 1,
             "sku": "PAPER-A4", "unit_price": "5.00", "pack_size": 1, "moq": 1,
             "lead_time_days": 2, "effective_lead_time_days": 2,
             "order_fee": "0", "shipping_fee": "0", "free_shipping_threshold": "0",
             "minimum_order_amount": "0", "price_breaks": []},
            {"supplier_id": 3, "supplier_name": "West", "product_id": 1,
             "sku": "PAPER-A4", "unit_price": "5.60", "pack_size": 1, "moq": 1,
             "lead_time_days": 3, "effective_lead_time_days": 3,
             "order_fee": "0", "shipping_fee": "0", "free_shipping_threshold": "0",
             "minimum_order_amount": "0", "price_breaks": []},
        ]
        self.snapshot = {
            "context": {
                "run_id": "offline-scripted-run", "scenario_key": "budget",
                "sim_now": "2026-03-01T00:00:00+00:00",
                "deadline": "2026-03-15T23:59:59+00:00",
                "budget": "20000.00", "budget_spent": "1000.00",
                "budget_remaining": "19000.00", "currency": "USD",
                "allowed_skus": ["PAPER-A4"],
            },
            "inventory": [{
                "product_id": 1, "sku": "PAPER-A4", "product_name": "A4 Copy Paper",
                "unit_name": "ream", "daily_demand": "20", "is_active": True,
                "on_hand": 80, "safety_stock": 40, "on_order": 200,
                "available_after_safety": 40, "inventory_position": 280,
                "cumulative_cap": 1200, "cap_committed": 200,
            }],
            "sales_history": sales,
            "supplier_options": offers,
            "supplier_messages": [],
            "sent_orders": [{
                "purchase_order_id": 77, "supplier_id": 2, "supplier_name": "North",
                "sent_at": "2026-03-01T00:00:00+00:00",
                "due_at": "2026-03-08T00:00:00+00:00",
                "lines": [{"product_id": 1, "sku": "PAPER-A4", "quantity": 200}],
            }],
            "purchase_orders": [{
                "purchase_order_id": 77, "supplier_id": 2, "supplier_name": "North",
                "status": "sent", "created_at": "2026-03-01T00:00:00+00:00",
                "sent_at": "2026-03-01T00:00:00+00:00",
                "due_at": "2026-03-08T00:00:00+00:00", "order_total": "1000.00",
                "lines": [{"product_id": 1, "sku": "PAPER-A4", "quantity": 200}],
            }],
        }
        self.decision = None

    def rpc(self, name, params):
        return ScenarioRpc(self, name, params)


class ScriptedToolModel:
    """Offline agent model double that follows the live tool graph contract."""

    actions = [
        ("list_inventory", {}),
        ("get_supplier_messages", {}),
        ("get_supplier_options", {"sku": "PAPER-A4"}),
        ("cancel_purchase_order", {"purchase_order_id": 77}),
        ("list_inventory", {}),
        ("plan_orders", {"only_skus": ["PAPER-A4"]}),
        ("log_decision", {"decision": {
            "scenario": "budget", "message": "North reported a 6-day delay.",
            "cancelled_order_id": 77, "replacement_supplier": "West",
        }}),
    ]

    def __init__(self):
        self.round = 0
        self.bound_tools = []
        self.tool_results = {}

    def bind_tools(self, tools, **_kwargs):
        self.bound_tools = tools
        return self

    def invoke(self, messages):
        for message in messages:
            if getattr(message, "type", "") == "tool":
                self.tool_results[message.name] = message.content
        if self.round == 3:
            reports = json.loads(self.tool_results["get_supplier_messages"])
            options = json.loads(self.tool_results["get_supplier_options"])
            orders = json.loads(self.tool_results["list_inventory"])["existing_orders"]
            delay_seen = any(
                row["supplier_name"] == "North"
                and row["lead_time_days_override"] == 6
                and "Delivery update" in row["message"]
                for row in reports
            )
            options_support_cancellation = any(
                row["supplier_name"] == "North" and row["effective_lead_time_days"] == 6
                for row in options
            )
            affected_order_open = any(
                row["purchase_order_id"] == 77 and row["status"] == "sent"
                for row in orders
            )
            if not (delay_seen and options_support_cancellation and affected_order_open):
                return AIMessage(content="No cancellation: delay evidence and open order did not match.")
        if self.round >= len(self.actions):
            return AIMessage(content="North's order was cancelled after the delay report. I proposed a West replacement, arriving before the projected stockout.")
        name, args = self.actions[self.round]
        self.round += 1
        return AIMessage(content="", tool_calls=[{
            "name": name, "args": args, "id": f"scenario-call-{self.round}",
            "type": "tool_call",
        }])


class Stage5CombinedScenarioRunTests(unittest.TestCase):
    def test_clock_message_delay_cancellation_and_replan_run_through_agent_graph(self):
        client = ScenarioClient()
        service = InventoryService(client)
        advance_clock(client, 1440, seed=3)
        model = ScriptedToolModel()
        tools = create_model_tools(service)
        graph = build_inventory_graph(model, tools)
        result = graph.invoke({
            "messages": [(
                "user",
                "North reported a delay. Correct the simulated order: review the message and effective options, cancel it if needed, and propose an affordable alternative.",
            )],
        }, {"recursion_limit": 30})

        notes = client.snapshot["supplier_messages"]
        north_note = next(note for note in notes if note["supplier_name"] == "North")
        self.assertEqual(north_note["lead_time_days_override"], 6)
        self.assertEqual(north_note["created_at"], "2026-03-01T01:08:00+00:00")
        self.assertEqual(client.snapshot["context"]["sim_now"], "2026-03-02T00:00:00+00:00")
        self.assertEqual(client.snapshot["inventory"][0]["on_hand"], 60)
        self.assertEqual(client.snapshot["purchase_orders"][0]["status"], "cancelled")
        self.assertEqual(client.snapshot["supplier_options"][0]["effective_lead_time_days"], 6)
        self.assertEqual(client.decision["cancelled_order_id"], 77)
        plan = json.loads(model.tool_results["plan_orders"])
        self.assertEqual(plan["as_of"], "2026-03-02T00:00:00+00:00")
        self.assertEqual(plan["orders"][0]["supplier_name"], "West")
        self.assertEqual(plan["orders"][0]["lines"][0]["quantity"], 254)
        self.assertEqual(plan["orders"][0]["lines"][0]["effective_lead_time_days"], 3)
        self.assertEqual(plan["orders"][0]["lines"][0]["stockout_date"], "2026-03-06")
        self.assertEqual(plan["orders"][0]["lines"][0]["delivery_gap"], False)
        self.assertEqual(plan["planned_total"], "1422.40")
        self.assertEqual(result["messages"][-1].content.startswith("North's order was cancelled"), True)


if __name__ == "__main__":
    unittest.main()
