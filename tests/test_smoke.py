import unittest
from api.gateway import dispatch

class SmokeTests(unittest.TestCase):
    def test_partial_carton(self):
        self.assertEqual(dispatch("catalog.bundle", {"units": 7, "per_carton": 3}), 3)
    def test_reservation_before_expiration(self):
        self.assertTrue(dispatch("receiving.readiness", {"occurred_s": 9, "expires_s": 10}))
    def test_reservation_after_expiration(self):
        self.assertFalse(dispatch("receiving.readiness", {"occurred_s": 11, "expires_s": 10}))
    def test_reservation_inactive_at_expiration_second(self):
        self.assertFalse(dispatch("receiving.readiness", {"occurred_s": 10, "expires_s": 10}))
