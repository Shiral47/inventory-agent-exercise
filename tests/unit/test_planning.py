import unittest
from datetime import date, timedelta
from decimal import Decimal

from inventory_agent.planning import (
    ceil_to_pack,
    delivered_order_cost,
    estimate_demand,
    eoq_candidates,
    eoq_raw,
    project_stockout,
    rounded_eoq,
    unit_price_for_quantity,
)


class PlanningTests(unittest.TestCase):
    def test_eoq_example_and_rounding(self):
        self.assertEqual(eoq_raw(1000, 10, 2), Decimal("100"))
        self.assertEqual(rounded_eoq(441, 1, 8), 11)  # sqrt(110.25) is 10.5

    def test_pack_and_moq_round_up(self):
        self.assertEqual(ceil_to_pack(101, pack_size=12, moq=24), 108)
        self.assertEqual(ceil_to_pack(9, pack_size=10, moq=20), 20)
        with self.assertRaises(ValueError):
            ceil_to_pack(10, pack_size=0)

    def test_all_unit_discount_price_break(self):
        breaks = [{"min_quantity": 500, "unit_price": "0.95"}]
        self.assertEqual(unit_price_for_quantity("1.00", breaks, 100), Decimal("1.00"))
        self.assertEqual(unit_price_for_quantity("1.00", breaks, 500), Decimal("0.95"))

    def test_eoq_evaluates_discount_shipping_and_minimum_candidates(self):
        offer = {
            "unit_price": "1.00", "price_breaks": [{"min_quantity": 500, "unit_price": "0.95"}],
            "pack_size": 1, "moq": 1, "order_fee": "20.00", "shipping_fee": "30.00",
            "free_shipping_threshold": "600.00", "minimum_order_amount": "100.00",
        }
        candidates = eoq_candidates(Decimal("1000"), offer)
        quantities = {item["quantity"] for item in candidates}
        self.assertIn(500, quantities)  # discount threshold
        self.assertIn(600, quantities)  # free-shipping threshold at base price
        self.assertTrue(all(item["annual_relevant_cost"] >= 0 for item in candidates))
        self.assertEqual(eoq_candidates(Decimal(0), offer)[0]["quantity"], 0)

    def test_zero_demand_has_zero_eoq_and_no_stockout(self):
        self.assertEqual(eoq_raw(0, 10, 2), Decimal(0))
        self.assertIsNone(project_stockout(100, 0, date(2026, 3, 1), [], "PENS-BOX"))

    def test_annotated_aggregate_exclusion_keeps_90_day_denominator(self):
        end = date(2026, 3, 1)
        start = end - timedelta(days=89)
        sales = []
        for offset in range(90):
            day = start + timedelta(days=offset)
            quantity = 10 + (900 if day == date(2026, 2, 14) else 0)
            sales.append({
                "sku": "PENS-BOX", "sale_id": day.isoformat(), "sale_date": day,
                "quantity": quantity,
                "annotation": "one-off aggregate" if day == date(2026, 2, 14) else None,
            })
        full = estimate_demand("PENS-BOX", sales, end)
        cleaned = estimate_demand("PENS-BOX", sales, end, ["2026-02-14"])
        self.assertEqual(full.days, 90)
        self.assertEqual(cleaned.observed_quantity, 890)
        self.assertEqual(cleaned.average_daily_demand, Decimal(890) / Decimal(90))
        with self.assertRaisesRegex(ValueError, "annotated"):
            estimate_demand("PENS-BOX", sales, end, ["2026-02-13"])
        with self.assertRaisesRegex(ValueError, "in-window"):
            estimate_demand("PENS-BOX", sales, end, ["2025-01-01"])

    def test_consolidation_costs_620_vs_750(self):
        supplier = {
            "order_fee": "20.00", "shipping_fee": "30.00",
            "free_shipping_threshold": "600.00", "minimum_order_amount": "100.00",
        }
        pens, notebooks, markers = [(100, "1.00", []), (100, "3.00", []), (100, "2.00", [])]
        combined = delivered_order_cost(supplier, [pens, notebooks, markers])
        split = sum(
            delivered_order_cost(supplier, [line])["total"]
            for line in (pens, notebooks, markers)
        )
        self.assertEqual(combined["total"], Decimal("620.00"))
        self.assertEqual(split, Decimal("750.00"))

    def test_supplier_minimum_rejected(self):
        with self.assertRaisesRegex(ValueError, "minimum"):
            delivered_order_cost(
                {"order_fee": 20, "shipping_fee": 30, "free_shipping_threshold": 600,
                 "minimum_order_amount": 100},
                [(10, 1, [])],
            )

    def test_scheduled_receipt_applies_at_due_day_start(self):
        start = date(2026, 3, 1)
        sent = [{"due_at": "2026-03-02T00:00:00+00:00",
                 "lines": [{"sku": "PAPER-A4", "quantity": 2}]}]
        self.assertEqual(
            project_stockout(2, 2, start, sent, "PAPER-A4"),
            date(2026, 3, 3),
        )
        self.assertEqual(
            project_stockout(2, 2, start, [], "PAPER-A4"),
            date(2026, 3, 2),
        )


if __name__ == "__main__":
    unittest.main()
