"""Owner order 2026-12-23: tax from the customer, separate line.

New York City pickup = New York City tax 8.875% (rate already in
blacklane_pricing.NYC_TAX_RATE). Hourly total unchanged:
base + tax = total.
"""
import os
import sys
import unittest
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blacklane_pricing import NYC_TAX_RATE, tax_rate_for_pickup  # noqa: E402
from pricing import compute_hourly  # noqa: E402

D = Decimal


class TaxSeparateLineTests(unittest.TestCase):
    def test_nyc_rate_is_8875(self):
        self.assertEqual(NYC_TAX_RATE, D("0.08875"))

    def test_nyc_pickup_label_and_rate(self):
        rate, label = tax_rate_for_pickup(
            "JFK Airport, Queens, NY",
            {"state": "NY", "county": "Queens County", "city": "New York"})
        self.assertEqual(rate, D("0.08875"))
        self.assertEqual(label, "New York City tax")

    def test_hourly_tax_split_total_unchanged(self):
        r = compute_hourly(2, "sedan", tax_rate=NYC_TAX_RATE)
        self.assertEqual(r["total"], D("218.32"))
        self.assertEqual(r["base"] + r["tax"], r["total"])
        self.assertGreater(r["tax"], D("0.00"))
        # 218.32 / 1.08875 = 200.52 base, tax 17.80
        self.assertEqual(r["base"], D("200.52"))
        self.assertEqual(r["tax"], D("17.80"))

    def test_hourly_no_rate_no_tax(self):
        r = compute_hourly(2, "sedan")
        self.assertEqual(r["tax"], D("0.00"))
        self.assertEqual(r["base"], r["total"])

    def test_js_shows_tax_line(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name in ("customer.js", "customer-app.js"):
            with open(os.path.join(root, "static", "js", name)) as fh:
                js = fh.read()
            self.assertIn("New York City tax", js)
            self.assertIn("hourlyTaxLabel", js)
            # one-way tax row always shown, not only when > 0
            self.assertIn("rows.push([b.tax_label", js)


if __name__ == "__main__":
    unittest.main()
