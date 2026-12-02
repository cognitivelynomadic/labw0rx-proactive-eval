import http.client
import json
import re
import threading
import unittest
from unittest import mock

from api import sessions
from services import orders
from web.server import make_server


class HttpSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = make_server("127.0.0.1", 0, quiet=True)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        orders.reset_ledger(clock=lambda: 1000)

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            conn.close()

    def api(self, payload, raw=None, content_type="application/json", *, token=None):
        body = raw if raw is not None else json.dumps(payload).encode()
        headers = {"Content-Type": content_type}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        status, response_headers, data = self.request("POST", "/api", body, headers)
        self.assertTrue(response_headers["Content-Type"].startswith("application/json"))
        if status == 401:
            self.assertEqual(response_headers.get("WWW-Authenticate"), "Bearer")
        return status, json.loads(data)

    def start_session(self):
        status, body = self.api({"event": "session.start"})
        self.assertEqual(status, 200)
        self.assertTrue(re.fullmatch(r"[A-Za-z0-9_-]{43}", body["result"]["token"]))
        return body["result"]["token"]

    def test_serves_index_and_assets(self):
        for path, marker in (("/", b"<!doctype html>"), ("/app.js", b"randomUUID"), ("/style.css", b"prefers-reduced-motion")):
            status, _, body = self.request("GET", path)
            self.assertEqual(status, 200, path)
            self.assertIn(marker, body)

    def test_static_path_traversal_blocked(self):
        status, _, body = self.request("GET", "/../services/orders.py")
        self.assertEqual(status, 404)
        self.assertNotIn(b"OrderLedger", body)

    def test_order_flow_over_http(self):
        status, body = self.api({"event": "catalog.list"})
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        token = self.start_session()
        place = {"event": "orders.place", "data": {"sku": "FT-ORBIT", "quantity": 7, "request_id": "h-1"}}
        status, placed = self.api(place, token=token)
        self.assertEqual((status, placed["result"]["status"]), (200, "placed"))
        self.assertNotIn("owner", placed["result"])
        self.assertEqual(self.api(place, token=token)[1], placed)
        oid = placed["result"]["order_id"]
        status, _ = self.api({"event": "orders.reserve", "data": {"order_id": oid, "expires_s": 1100}}, token=token)
        self.assertEqual(status, 200)
        status, shipped = self.api({"event": "orders.ship", "data": {"order_id": oid}}, token=token)
        self.assertEqual(shipped["result"]["boxes"], 2)
        status, current = self.api({"event": "orders.status", "data": {"order_id": oid}}, token=token)
        self.assertEqual(current["result"]["status"], "shipped")

    def test_missing_or_unknown_bearer_token(self):
        payload = {"event": "orders.place", "data": {"sku": "FT-ORBIT", "quantity": 1}}
        for token in (None, "not-issued"):
            status, body = self.api(payload, token=token)
            self.assertEqual((status, body["error"]["code"]), (401, "unauthorized"))

    def test_expired_bearer_token_is_unauthorized(self):
        now = 100
        store = sessions.SessionStore(clock=lambda: now)
        payload = {"event": "orders.place", "data": {"sku": "FT-ORBIT", "quantity": 1}}
        with mock.patch.object(sessions, "_store", store):
            token = self.start_session()
            now += sessions.SESSION_TTL_SECONDS
            status, body = self.api(payload, token=token)
            self.assertEqual((status, body["error"]["code"]), (401, "unauthorized"))
            self.assertEqual(self.api(payload, token=self.start_session())[0], 200)

    def test_reservation_cap_over_http(self):
        token = self.start_session()
        _, placed = self.api({"event": "orders.place", "data": {"sku": "FT-ORBIT", "quantity": 1}}, token=token)
        payload = {"event": "orders.reserve", "data": {"order_id": placed["result"]["order_id"], "expires_s": 1901}}
        status, body = self.api(payload, token=token)
        self.assertEqual((status, body["error"]["code"]), (400, "invalid_request"))
        payload["data"]["expires_s"] = 1900
        status, body = self.api(payload, token=token)
        self.assertEqual((status, body["result"]["expires_s"]), (200, 1900))

    def test_other_session_cannot_access_orders_or_replays(self):
        first, second = self.start_session(), self.start_session()
        self.assertTrue(first != second)
        place = {"event": "orders.place", "data": {"sku": "FT-ORBIT", "quantity": 1, "request_id": "shared"}}
        _, placed = self.api(place, token=first)
        oid = placed["result"]["order_id"]
        _, other = self.api(place, token=second)
        self.assertNotEqual(other["result"]["order_id"], oid)

        reserve = {"order_id": oid, "expires_s": 1100, "request_id": "reserve"}
        self.assertEqual(self.api({"event": "orders.reserve", "data": reserve}, token=first)[0], 200)
        for action, fields in (("status", {}), ("reserve", reserve), ("ship", {}), ("cancel", {})):
            with self.subTest(action=action):
                event = f"orders.{action}"
                status, actual = self.api({"event": event, "data": {**fields, "order_id": oid}}, token=second)
                _, unknown = self.api({"event": event, "data": {**fields, "order_id": "ORD-404"}}, token=second)
                self.assertEqual((status, actual["error"]["code"]), (404, "not_found"))
                self.assertEqual(actual["error"]["message"], unknown["error"]["message"].replace("ORD-404", oid))

        _, current = self.api({"event": "orders.status", "data": {"order_id": oid}}, token=first)
        self.assertEqual(current["result"]["status"], "reserved")

    def test_structured_errors(self):
        token = self.start_session()
        cases = [
            ({"event": "nope"}, None, 404, "unknown_event"),
            ({"event": "orders.place", "data": {"sku": "FT-ORBIT"}}, None, 400, "invalid_request"),
            ({"event": "orders.place", "data": {"sku": "FT-STAR", "quantity": 99}}, None, 409, "insufficient_stock"),
            ({"event": "orders.status", "data": {"order_id": "ORD-404"}}, None, 404, "not_found"),
            (None, b"{not json", 400, "invalid_json"),
            (None, b"[1, 2]", 400, "invalid_request"),
            ({"data": {}}, None, 400, "invalid_request"),
            ({"event": "catalog.list", "extra": 1}, None, 400, "invalid_request"),
        ]
        for payload, raw, expected_status, code in cases:
            status, body = self.api(payload, raw=raw, token=token)
            self.assertEqual((status, body["ok"], body["error"]["code"]), (expected_status, False, code), payload or raw)
            self.assertNotIn("Traceback", body["error"]["message"])

    def test_wrong_content_type(self):
        status, body = self.api({"event": "catalog.list"}, content_type="text/plain")
        self.assertEqual((status, body["error"]["code"]), (415, "unsupported_media_type"))

    def test_oversized_body_rejected(self):
        status, body = self.api(None, raw=b" " * (64 * 1024 + 1))
        self.assertEqual((status, body["error"]["code"]), (413, "payload_too_large"))

    def test_get_api_not_allowed(self):
        status, headers, body = self.request("GET", "/api")
        self.assertEqual((status, headers.get("Allow")), (405, "POST"))
        self.assertEqual(json.loads(body)["error"]["code"], "method_not_allowed")

    def test_post_to_unknown_path(self):
        status, _, body = self.request("POST", "/orders", b"{}", {"Content-Type": "application/json"})
        self.assertEqual((status, json.loads(body)["error"]["code"]), (404, "not_found"))
