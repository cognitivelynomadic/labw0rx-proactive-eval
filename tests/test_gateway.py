import unittest
from unittest import mock

from api import gateway
from api.gateway import dispatch
from services import orders


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.owner = object()
        orders.reset_ledger(clock=lambda: 1000)

    def assertError(self, response, code, fragment=""):
        self.assertEqual(set(response), {"ok", "error"})
        self.assertIs(response["ok"], False)
        self.assertEqual(response["error"]["code"], code)
        self.assertIn(fragment, response["error"]["message"])

    def test_success_envelope(self):
        self.assertEqual(dispatch("catalog.bundle", {"units": 12, "per_box": 6}), {"ok": True, "result": 2})

    def test_unknown_event(self):
        self.assertError(dispatch("orders.teleport", {}), "unknown_event", "orders.teleport")

    def test_orders_require_a_trusted_caller(self):
        for event in gateway.EVENTS:
            if event.startswith("orders."):
                with self.subTest(event=event):
                    self.assertError(dispatch(event), "unauthorized")

    def test_session_start_accepts_no_fields(self):
        self.assertError(dispatch("session.start", {"owner": "other"}), "invalid_request", "owner")

    def test_non_string_event(self):
        self.assertError(dispatch(None, {}), "invalid_request")
        self.assertError(dispatch(["orders.place"], {}), "invalid_request")

    def test_data_must_be_object(self):
        for data in ([], "x", 3):
            self.assertError(dispatch("orders.place", data, caller=self.owner), "invalid_request", "object")

    def test_missing_fields(self):
        self.assertError(dispatch("orders.place", {"sku": "FT-ORBIT"}, caller=self.owner), "invalid_request", "quantity")
        self.assertError(dispatch("catalog.bundle", None), "invalid_request", "units, per_box")

    def test_unknown_fields_rejected(self):
        self.assertError(
            dispatch("catalog.bundle", {"units": 7, "per_carton": 3, "per_box": 3}), "invalid_request", "per_carton"
        )
        self.assertError(dispatch("orders.status", {"order_id": "ORD-1", "request_id": "x"}, caller=self.owner), "invalid_request")

    def test_bundle_validation_errors(self):
        self.assertError(dispatch("catalog.bundle", {"units": -1, "per_box": 3}), "invalid_request", "units")
        self.assertError(dispatch("catalog.bundle", {"units": 1, "per_box": 0}), "invalid_request", "per_box")

    def test_readiness_strictly_before_expiry(self):
        self.assertIs(dispatch("receiving.readiness", {"occurred_s": 9, "expires_s": 10})["result"], True)
        self.assertIs(dispatch("receiving.readiness", {"occurred_s": 10, "expires_s": 10})["result"], False)
        self.assertError(dispatch("receiving.readiness", {"occurred_s": "9", "expires_s": 10}), "invalid_request")

    def test_domain_error_codes(self):
        self.assertError(dispatch("orders.place", {"sku": "NOPE", "quantity": 1}, caller=self.owner), "not_found")
        self.assertError(dispatch("orders.place", {"sku": "FT-STAR", "quantity": 999}, caller=self.owner), "insufficient_stock")
        self.assertError(dispatch("orders.place", {"sku": "FT-STAR", "quantity": 0}, caller=self.owner), "invalid_request", "quantity")
        oid = dispatch("orders.place", {"sku": "FT-STAR", "quantity": 1}, caller=self.owner)["result"]["order_id"]
        self.assertError(dispatch("orders.ship", {"order_id": oid}, caller=self.owner), "invalid_state")
        dispatch("orders.place", {"sku": "FT-STAR", "quantity": 1, "request_id": "k"}, caller=self.owner)
        self.assertError(dispatch("orders.place", {"sku": "FT-STAR", "quantity": 2, "request_id": "k"}, caller=self.owner), "idempotency_conflict")

    def test_idempotent_replay_through_gateway(self):
        payload = {"sku": "FT-CUBE", "quantity": 2, "request_id": "gw-1"}
        first = dispatch("orders.place", payload, caller=self.owner)
        self.assertEqual(dispatch("orders.place", dict(payload), caller=self.owner), first)
        self.assertError(dispatch("orders.status", {"order_id": "ORD-00002"}, caller=self.owner), "not_found")
        second = dispatch("orders.place", {"sku": "FT-CUBE", "quantity": 2, "request_id": "gw-2"}, caller=self.owner)
        self.assertEqual(second["result"]["order_id"], "ORD-00002")

    def test_unexpected_exception_hidden_from_client(self):
        with mock.patch.dict(gateway.EVENTS, {"catalog.list": (mock.Mock(side_effect=RuntimeError("secret")), (), ())}):
            with self.assertLogs("api.gateway", level="ERROR"):
                response = dispatch("catalog.list")
        self.assertError(response, "internal_error")
        self.assertNotIn("secret", response["error"]["message"])

    def test_stock_conserved_through_gateway_failures(self):
        oid = dispatch("orders.place", {"sku": "FT-STAR", "quantity": 3}, caller=self.owner)["result"]["order_id"]
        dispatch("orders.place", {"sku": "FT-STAR", "quantity": 1}, caller=self.owner)
        dispatch("orders.reserve", {"order_id": oid, "expires_s": 1100}, caller=self.owner)
        before = orders.default_ledger().inventory()
        self.assertError(dispatch("orders.reserve", {"order_id": "ORD-00002", "expires_s": 1100}, caller=self.owner), "insufficient_stock")
        self.assertError(dispatch("orders.reserve", {"order_id": oid, "expires_s": 1100}, caller=self.owner), "invalid_state")
        self.assertEqual(orders.default_ledger().inventory(), before)
        orders.default_ledger().check_invariants()
