import unittest
from inventory_agent.planning import inventory_position, reorder_quantity, risk_level, within_budget


class PlanningTests(unittest.TestCase):
    def test_pack_rounding_and_position(self):
        plan = reorder_quantity(8, 2, 1, 3, 4, 2, 6)
        self.assertEqual((plan.quantity, plan.inventory_position, plan.target_stock), (12, 9, 18))

    def test_no_reorder_when_target_met(self):
        self.assertEqual(reorder_quantity(50, 0, 0, 2, 3, 1).quantity, 0)

    def test_reject_negative_counts(self):
        with self.assertRaises(ValueError):
            inventory_position(-1, 0)

    def test_risk_and_budget(self):
        self.assertEqual(risk_level(3, 4), "critical")
        self.assertTrue(within_budget([(2, 4.5)], 9))
        self.assertFalse(within_budget([(3, 4.5)], 9))


if __name__ == "__main__":
    unittest.main()
