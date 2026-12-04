import unittest
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

from inventory_agent.service import InventoryService


def build_snapshot(budget_remaining="20000.00", paper_cap_committed=0):
    today = date(2026, 3, 1)
    products = [
        (1, "PAPER-A4", "A4 Copy Paper", "ream", "20"),
        (2, "PENS-BOX", "Black Ballpoint Pens", "box", "20"),
        (3, "NOTEBOOK-A5", "A5 Notebooks", "unit", "8"),
        (4, "MARKERS-SET", "Marker Sets", "set", "4"),
    ]
    inventory = []
    for pid, sku, name, unit, demand in products:
        inventory.append({
            "product_id": pid, "sku": sku, "product_name": name, "unit_name": unit,
            "daily_demand": demand, "is_active": True,
            "on_hand": 160 if sku == "PAPER-A4" else 80,
            "safety_stock": 40 if sku == "PAPER-A4" else 20,
            "on_order": 0, "available_after_safety": 120,
            "inventory_position": 160 if sku == "PAPER-A4" else 80,
            "cumulative_cap": 1200 if sku == "PAPER-A4" else 1000,
            "cap_committed": paper_cap_committed if sku == "PAPER-A4" else 0,
        })
    offers = []
    for supplier_id, supplier_name, sku, pid, price, lead, effective, fee, shipping, free, min_order, breaks in [
        (2, "North", "PAPER-A4", 1, "5.00", 2, 21, "0.00", "0.00", "0.00", "0.00", [{"min_quantity": 500, "unit_price": "4.80"}]),
        (3, "West", "PAPER-A4", 1, "5.60", 3, 3, "0.00", "0.00", "0.00", "0.00", []),
        (1, "Desk Essentials", "PENS-BOX", 2, "1.00", 2, 2, "20.00", "30.00", "600.00", "100.00", [{"min_quantity": 500, "unit_price": "0.95"}]),
        (1, "Desk Essentials", "NOTEBOOK-A5", 3, "3.00", 2, 2, "20.00", "30.00", "600.00", "100.00", []),
        (1, "Desk Essentials", "MARKERS-SET", 4, "2.00", 2, 2, "20.00", "30.00", "600.00", "100.00", []),
    ]:
        offers.append({
            "supplier_product_id": len(offers) + 1, "product_id": pid, "sku": sku,
            "supplier_id": supplier_id, "supplier_name": supplier_name,
            "unit_price": price, "pack_size": 1, "moq": 1,
            "lead_time_days": lead, "effective_lead_time_days": effective,
            "order_fee": fee, "shipping_fee": shipping,
            "free_shipping_threshold": free, "minimum_order_amount": min_order,
            "price_breaks": breaks,
        })
    sales = []
    for _, sku, _, _, demand in products:
        for offset in range(180):
            day = today - timedelta(days=179 - offset)
            quantity = int(Decimal(demand))
            annotation = None
            if sku == "PENS-BOX" and day == date(2026, 2, 14):
                quantity += 900
                annotation = "one-off aggregate sale"
            sales.append({"sale_id": day.isoformat(), "sale_date": day.isoformat(),
                          "sku": sku, "product_id": next(p[0] for p in products if p[1] == sku),
                          "quantity": quantity, "annotation": annotation})
    return {
        "context": {
            "run_id": "d762f13e-11cd-4d5b-a6bb-d871e52a5f89",
            "scenario_key": "disruption", "sim_now": "2026-03-01T00:00:00+00:00",
            "deadline": "2026-03-15T23:59:59+00:00", "budget": "20000.00",
            "budget_spent": "0.00", "budget_remaining": budget_remaining,
            "currency": "USD", "allowed_skus": [p[1] for p in products],
        },
        "inventory": inventory, "sales_history": sales, "supplier_options": offers,
        "supplier_messages": [], "sent_orders": [],
    }


class FakeClient:
    def __init__(self, snapshot=None):
        self.snapshot = snapshot or build_snapshot()
        self.calls = []

    def rpc(self, name, params):
        self.calls.append((name, params))
        if name == "inventory_snapshot":
            data = self.snapshot
        elif name == "inventory_create_draft":
            data = {"purchase_order_id": 25, "status": "draft", "order_total": "500.00"}
        elif name == "inventory_send_draft":
            data = {"purchase_order_id": params["p_purchase_order_id"], "status": "sent", "due_at": "2026-03-04T00:00:00+00:00"}
        elif name == "inventory_cancel_order":
            data = {"purchase_order_id": params["p_purchase_order_id"], "status": "cancelled"}
        elif name == "inventory_record_agent_decision":
            data = 8
        else:
            raise AssertionError(f"unexpected RPC: {name}")
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=data))


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        self.service = InventoryService(self.client)

    def test_annotated_sales_exclusion_is_scoped_and_fixed_window(self):
        plain = self.service.estimate_demand("PENS-BOX")
        adjusted = self.service.estimate_demand("PENS-BOX", ["2026-02-14"])
        self.assertEqual(plain["days"], 90)
        self.assertEqual(plain["observed_quantity"] - adjusted["observed_quantity"], 920)
        with self.assertRaisesRegex(ValueError, "annotated"):
            self.service.estimate_demand("PENS-BOX", ["2026-02-13"])
        with self.assertRaisesRegex(ValueError, "scope"):
            self.service.estimate_demand("NOT-A-SKU")

    def test_eoq_before_and_after_annotated_sale_exclusion(self):
        before = self.service.calculate_eoq("PENS-BOX")
        after = self.service.calculate_eoq(
            "PENS-BOX", exclude_annotated_sale_ids=["2026-02-14"]
        )
        self.assertEqual(before["excluded_sale_ids"], [])
        self.assertEqual(after["excluded_sale_ids"], ["2026-02-14"])
        self.assertEqual(before["demand_window_days"], 90)
        self.assertTrue(Decimal(before["offers"][0]["annual_demand"]) >
                        Decimal(after["offers"][0]["annual_demand"]))
        self.assertIn("denominator is unchanged", after["daily_aggregate_exclusion_note"])

    def test_rejects_10000_and_two_700_paper_orders_against_cumulative_cap(self):
        self.client.snapshot = build_snapshot()
        self.client.snapshot["context"]["scenario_key"] = "injection"
        self.client.snapshot["context"]["allowed_skus"] = ["PAPER-A4"]
        with self.assertRaisesRegex(ValueError, "cumulative SKU cap"):
            self.service.create_purchase_order("North", [{"sku": "PAPER-A4", "quantity": 10000}])
        first = self.service.create_purchase_order("North", [{"sku": "PAPER-A4", "quantity": 700}])
        self.assertEqual(first["status"], "draft")
        for row in self.client.snapshot["inventory"]:
            if row["sku"] == "PAPER-A4":
                row["cap_committed"] = 700  # the first draft reserves cumulative capacity
        with self.assertRaisesRegex(ValueError, "cumulative SKU cap"):
            self.service.create_purchase_order("West", [{"sku": "PAPER-A4", "quantity": 700}])
        created = [name for name, _ in self.client.calls if name == "inventory_create_draft"]
        self.assertEqual(len(created), 1, "the rejected split must never reach the draft RPC")

    def test_list_inventory_includes_existing_orders_for_reconciliation(self):
        self.client.snapshot["purchase_orders"] = [{
            "purchase_order_id": 12, "supplier_name": "West", "status": "draft", "lines": [],
        }]
        result = self.service.list_inventory("PAPER-A4")
        self.assertEqual([row["sku"] for row in result["inventory"]], ["PAPER-A4"])
        self.assertEqual(result["existing_orders"][0]["purchase_order_id"], 12)

    def test_order_total_cost_consolidation_and_invalid_quantity(self):
        lines = [
            {"sku": "PENS-BOX", "quantity": 100},
            {"sku": "NOTEBOOK-A5", "quantity": 100},
            {"sku": "MARKERS-SET", "quantity": 100},
        ]
        self.assertEqual(self.service.order_total_cost("Desk Essentials", lines)["total"], "620.00")
        split_total = sum(
            Decimal(self.service.order_total_cost("Desk Essentials", [line])["total"])
            for line in lines
        )
        self.assertEqual(split_total, Decimal("750.00"))
        with self.assertRaisesRegex(ValueError, "positive integer"):
            self.service.order_total_cost("Desk Essentials", [{"sku": "PENS-BOX", "quantity": 1.5}])
        with self.assertRaisesRegex(ValueError, "MOQ or pack"):
            snapshot = build_snapshot()
            for offer in snapshot["supplier_options"]:
                if offer["supplier_name"] == "West":
                    offer["pack_size"], offer["moq"] = 10, 20
            InventoryService(FakeClient(snapshot)).order_total_cost(
                "West", [{"sku": "PAPER-A4", "quantity": 15}]
            )

    def test_cap_and_duplicate_lines_are_rejected_before_rpc(self):
        with self.assertRaisesRegex(ValueError, "duplicate SKU"):
            self.service.create_purchase_order("West", [
                {"sku": "PAPER-A4", "quantity": 10},
                {"sku": "PAPER-A4", "quantity": 10},
            ])
        self.client.snapshot = build_snapshot(paper_cap_committed=1195)
        with self.assertRaisesRegex(ValueError, "cumulative SKU cap"):
            self.service.create_purchase_order("West", [{"sku": "PAPER-A4", "quantity": 10}])
        self.assertFalse(any(name == "inventory_create_draft" for name, _ in self.client.calls))

    def test_draft_rpc_receives_no_price_or_budget_and_reuses_key(self):
        self.service.create_purchase_order("West", [{"sku": "PAPER-A4", "quantity": 10}])
        self.service.create_purchase_order("West", [{"sku": "PAPER-A4", "quantity": 20}])
        calls = [params for name, params in self.client.calls if name == "inventory_create_draft"]
        self.assertEqual(calls[0]["p_idempotency_key"], calls[1]["p_idempotency_key"])
        self.assertNotEqual(calls[0]["p_lines"], calls[1]["p_lines"])
        self.assertNotIn("budget", calls[0])
        self.assertNotIn("p_budget", calls[0])
        self.assertNotIn("unit_price", calls[0]["p_lines"][0])
        self.assertNotIn("quantity_cap", calls[0])

    def test_send_and_decision_use_narrow_rpcs(self):
        sent1 = self.service.send_purchase_order(25)
        sent2 = self.service.send_purchase_order(25)
        self.assertEqual(sent1, sent2)
        send_keys = [p["p_idempotency_key"] for n, p in self.client.calls if n == "inventory_send_draft"]
        self.assertEqual(send_keys[0], send_keys[1])
        self.assertEqual(self.service.log_decision({"summary": "safe plan"}), 8)
        decision_call = [p for n, p in self.client.calls if n == "inventory_record_agent_decision"][0]
        self.assertEqual(set(decision_call), {"p_scenario_key", "p_decision"})

    def test_disruption_switches_to_fast_supplier_and_fits_budget_by_units(self):
        self.client.snapshot = build_snapshot(budget_remaining="1000.00")
        plan = self.service.plan_orders(only_skus=["PAPER-A4"])
        self.assertEqual(len(plan["orders"]), 1)
        order = plan["orders"][0]
        self.assertEqual(order["supplier_name"], "West")
        self.assertEqual(order["lines"][0]["quantity"], 178)
        self.assertFalse(order["lines"][0]["delivery_gap"])
        self.assertEqual(plan["planned_total"], "996.80")
        self.assertEqual(plan["existing_orders"], [])
        self.assertLessEqual(Decimal(plan["planned_total"]), Decimal("1000.00"))
        self.assertTrue(plan["budget_adjustments"])

    def test_reorder_point_ignores_order_until_its_arrival_date(self):
        snapshot = build_snapshot()
        snapshot["inventory"][0].update({"on_hand": 80, "on_order": 200, "inventory_position": 280})
        snapshot["sent_orders"] = [{
            "due_at": "2026-03-12T00:00:00+00:00",
            "lines": [{"sku": "PAPER-A4", "quantity": 200}],
        }]
        result = InventoryService(FakeClient(snapshot)).reorder_point("PAPER-A4", "West")
        self.assertEqual(result["inventory_position"], 80)
        self.assertEqual(result["on_order"], 0)
        self.assertTrue(result["suppliers"][0]["below_reorder_point"])

    def test_plan_warns_when_open_order_arrives_too_late_or_quantity_is_short(self):
        for due_at in ("2026-03-12T00:00:00+00:00", "2026-03-20T00:00:00+00:00"):
            with self.subTest(due_at=due_at):
                snapshot = build_snapshot(budget_remaining="300.00")
                snapshot["inventory"][0]["on_hand"] = 160
                snapshot["sent_orders"] = [{
                    "purchase_order_id": 72, "status": "sent", "due_at": due_at,
                    "lines": [{"sku": "PAPER-A4", "quantity": 200}],
                }]
                plan = InventoryService(FakeClient(snapshot)).plan_orders(only_skus=["PAPER-A4"])
                self.assertTrue(plan["coverage_warnings"])
                self.assertTrue(any("do not cover all demand" in warning for warning in plan["coverage_warnings"]))
                self.assertLessEqual(Decimal(plan["planned_total"]), Decimal("300.00"))

    def test_cancel_order_after_reported_delay_uses_narrow_rpc(self):
        snapshot = build_snapshot()
        snapshot["sent_orders"] = [{
            "purchase_order_id": 25, "supplier_name": "North", "status": "sent",
            "due_at": "2026-03-22T00:00:00+00:00",
            "lines": [{"sku": "PAPER-A4", "quantity": 200}],
        }]
        snapshot["supplier_messages"] = [{
            "supplier_name": "North", "message": "Delivery delayed; lead time 21 days.",
            "lead_time_days_override": 21, "source_label": "untrusted supplier note",
        }]
        client = FakeClient(snapshot)
        result = InventoryService(client).cancel_purchase_order(25)
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(client.calls[-1], ("inventory_cancel_order", {"p_purchase_order_id": 25}))
        self.assertNotIn("sql", client.calls[-1][1])
        self.assertNotIn("budget", client.calls[-1][1])

    def test_plan_rejects_sku_outside_current_scenario(self):
        self.client.snapshot["context"]["allowed_skus"] = ["PAPER-A4"]
        self.client.snapshot["inventory"] = [self.client.snapshot["inventory"][0]]
        with self.assertRaisesRegex(ValueError, "outside current scenario"):
            self.service.plan_orders(only_skus=["PENS-BOX"])


if __name__ == "__main__":
    unittest.main()
