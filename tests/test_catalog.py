import unittest

from services.catalog import DEMO_CATALOG, demo_catalog, quote_bundle


class QuoteBundleTests(unittest.TestCase):
    def test_zero_units_need_zero_boxes(self):
        self.assertEqual(quote_bundle(0, 6), 0)

    def test_exact_multiples_do_not_consume_extra_box(self):
        self.assertEqual(quote_bundle(6, 6), 1)
        self.assertEqual(quote_bundle(12, 6), 2)
        self.assertEqual(quote_bundle(1, 1), 1)

    def test_one_over_a_multiple_needs_another_box(self):
        self.assertEqual(quote_bundle(1, 6), 1)
        self.assertEqual(quote_bundle(7, 6), 2)
        self.assertEqual(quote_bundle(13, 6), 3)

    def test_rejects_negative_units(self):
        with self.assertRaisesRegex(ValueError, "units"):
            quote_bundle(-1, 6)

    def test_rejects_nonpositive_capacity(self):
        for per_box in (0, -3):
            with self.assertRaisesRegex(ValueError, "per_box"):
                quote_bundle(5, per_box)

    def test_rejects_non_integers(self):
        for units, per_box in ((1.5, 2), ("3", 2), (True, 2), (3, 2.0), (3, None)):
            with self.assertRaises(ValueError):
                quote_bundle(units, per_box)


class DemoCatalogTests(unittest.TestCase):
    def test_skus_are_unique_and_display_metadata_present(self):
        skus = [p["sku"] for p in DEMO_CATALOG]
        self.assertEqual(len(skus), len(set(skus)))
        for p in DEMO_CATALOG:
            self.assertTrue(p["emoji"])
            self.assertRegex(p["color"], r"^#[0-9a-f]{6}$")
            self.assertGreater(p["per_box"], 0)

    def test_demo_catalog_returns_independent_copies(self):
        copy = demo_catalog()
        copy[0]["stock"] = -99
        self.assertNotEqual(demo_catalog()[0]["stock"], -99)
