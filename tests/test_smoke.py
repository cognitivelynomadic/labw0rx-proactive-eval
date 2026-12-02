import unittest

from api.gateway import dispatch
from services import orders


class SmokeTests(unittest.TestCase):
    def setUp(self):
        self.owner = object()
        orders.reset_ledger(clock=lambda: 1000)

    def test_partial_box(self):
        self.assertEqual(dispatch("catalog.bundle", {"units": 7, "per_box": 3}), {"ok": True, "result": 3})

    def test_reservation_before_expiration(self):
        self.assertEqual(dispatch("receiving.readiness", {"occurred_s": 9, "expires_s": 10})["result"], True)

    def test_reservation_after_expiration(self):
        self.assertEqual(dispatch("receiving.readiness", {"occurred_s": 11, "expires_s": 10})["result"], False)

    def test_catalog_lists_fidget_toys(self):
        products = dispatch("catalog.list")["result"]
        self.assertGreaterEqual(len(products), 5)
        for product in products:
            for key in ("sku", "name", "price_cents", "stock", "per_box", "emoji", "color"):
                self.assertIn(key, product)

    def test_order_happy_path(self):
        placed = dispatch("orders.place", {"sku": "FT-ORBIT", "quantity": 7}, caller=self.owner)["result"]
        oid = placed["order_id"]
        dispatch("orders.reserve", {"order_id": oid, "expires_s": 1100}, caller=self.owner)
        shipped = dispatch("orders.ship", {"order_id": oid}, caller=self.owner)["result"]
        self.assertEqual((shipped["status"], shipped["boxes"]), ("shipped", 2))
        self.assertEqual(dispatch("orders.status", {"order_id": oid}, caller=self.owner)["result"]["status"], "shipped")
