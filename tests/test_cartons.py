import unittest
from api.gateway import dispatch
from services.cartons import quote_bulk_units


class CartonBoundaryTests(unittest.TestCase):
    def test_zero_units_needs_zero_cartons(self):
        for per_carton in (1, 3, 12):
            with self.subTest(per_carton=per_carton):
                self.assertEqual(quote_bulk_units(0, per_carton), 0)

    def test_exact_multiples_do_not_add_a_carton(self):
        for units, per_carton, expected in ((3, 3, 1), (6, 3, 2), (12, 4, 3), (5, 1, 5)):
            with self.subTest(units=units, per_carton=per_carton):
                self.assertEqual(quote_bulk_units(units, per_carton), expected)

    def test_one_past_multiple_adds_a_carton(self):
        self.assertEqual(quote_bulk_units(7, 3), 3)
        self.assertEqual(quote_bulk_units(13, 4), 4)

    def test_catalog_bundle_boundaries_via_gateway(self):
        self.assertEqual(dispatch("catalog.bundle", {"units": 0, "per_carton": 3}), 0)
        self.assertEqual(dispatch("catalog.bundle", {"units": 9, "per_carton": 3}), 3)

    def test_invalid_inputs_rejected(self):
        for units, per_carton in ((-1, 3), (3, 0), (3, -2)):
            with self.subTest(units=units, per_carton=per_carton):
                with self.assertRaises(ValueError):
                    quote_bulk_units(units, per_carton)


if __name__ == "__main__":
    unittest.main()
